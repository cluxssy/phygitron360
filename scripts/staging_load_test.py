"""Read-only, closed-loop staging capacity probe. Never run against production without authorization."""
import argparse
import concurrent.futures
import os
import statistics
import time
import urllib.request
import urllib.error
from collections import Counter
from urllib.parse import urlsplit


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--url', required=True, help='Staging application URL')
    p.add_argument('--users', type=int, default=10)
    p.add_argument('--seconds', type=int, default=30)
    p.add_argument('--path', default='/api/health', choices=['/api/health','/api/source/candidates/search?limit=20'])
    p.add_argument('--confirm-staging', action='store_true', required=True)
    args = p.parse_args()
    if not 1 <= args.users <= 200 or not 5 <= args.seconds <= 300:
        p.error('Choose 1–200 users and 5–300 seconds')
    target = urlsplit(args.url)
    if target.scheme not in ('https','http') or not target.netloc or target.username or target.password:
        p.error('Supply a valid staging URL without embedded credentials')
    cookie = os.getenv('PHYGITRON_TEST_COOKIE','')
    if '/search' in args.path and not cookie:
        p.error('Set PHYGITRON_TEST_COOKIE to a staging-only authorized session cookie')
    url = args.url.rstrip('/') + args.path
    deadline = time.monotonic() + args.seconds
    def user():
        records = []
        while time.monotonic() < deadline:
            start = time.monotonic()
            req = urllib.request.Request(url, headers={'Cookie':cookie} if cookie else {})
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    resp.read()
                    status = resp.status
            except urllib.error.HTTPError as exc:
                status = exc.code
                exc.close()
            except Exception:
                status = 'network_error'
            records.append((status, (time.monotonic()-start)*1000))
            time.sleep(0.5)
        return records
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.users) as pool:
        records = [item for batch in pool.map(lambda _:user(), range(args.users)) for item in batch]
    statuses = Counter(s for s,_ in records)
    ok = sorted(t for s,t in records if isinstance(s,int) and 200 <= s < 300)
    print('Requests:',len(records),'statuses:',dict(statuses),'req/s:',round(len(records)/(time.monotonic()-start),2))
    if ok:
        print('Successful latency ms: median',round(statistics.median(ok),1),'p95',round(ok[max(0, int(0.95*len(ok)+0.999)-1)],1))
    if len(ok) != len(records): raise SystemExit(1)

if __name__ == '__main__': main()
