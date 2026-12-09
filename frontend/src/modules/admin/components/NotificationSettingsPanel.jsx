import React, { useEffect, useState } from "react";
import { Bell, Clock, Mail, Save, Send, ShieldCheck, Users } from "lucide-react";
import toast from "react-hot-toast";
import api from "../../../core/api/axios";

const DAY_OPTIONS = [
  { value: "mon", label: "Monday" },
  { value: "tue", label: "Tuesday" },
  { value: "wed", label: "Wednesday" },
  { value: "thu", label: "Thursday" },
  { value: "fri", label: "Friday" },
  { value: "sat", label: "Saturday" },
  { value: "sun", label: "Sunday" },
];

const ROLE_LABELS = {
  org_admin: "Org Admins",
  manager: "Line Managers",
  employee: "Employee",
  candidate: "Candidate",
};

export default function NotificationSettingsPanel() {
  const [settings, setSettings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [triggeringWeekly, setTriggeringWeekly] = useState(false);
  const [lastDispatchResult, setLastDispatchResult] = useState(null);
  const [customEmailDrafts, setCustomEmailDrafts] = useState({});

  useEffect(() => {
    fetchSettings();
  }, []);

  const fetchSettings = async () => {
    setLoading(true);
    try {
      const res = await api.get("/admin/notification-settings");
      const list = res.data?.settings || [];
      setSettings(list);
      const drafts = {};
      list.forEach((item) => {
        drafts[item.event_key] = (item.custom_emails || []).join(", ");
      });
      setCustomEmailDrafts(drafts);
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Failed to load notification settings");
    } finally {
      setLoading(false);
    }
  };

  const toggleField = (eventKey, field) => {
    setSettings((prev) =>
      prev.map((item) =>
        item.event_key === eventKey ? { ...item, [field]: !item[field] } : item
      )
    );
  };

  const updateField = (eventKey, field, value) => {
    setSettings((prev) =>
      prev.map((item) =>
        item.event_key === eventKey ? { ...item, [field]: value } : item
      )
    );
  };

  const toggleRecipientRole = (eventKey, role) => {
    setSettings((prev) =>
      prev.map((item) => {
        if (item.event_key !== eventKey) return item;
        const current = item.recipient_roles || [];
        const exists = current.includes(role);
        return {
          ...item,
          recipient_roles: exists
            ? current.filter((r) => r !== role)
            : [...current, role],
        };
      })
    );
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const payload = {
        settings: settings.map((item) => {
          const rawCustom = customEmailDrafts[item.event_key] || "";
          const customEmails = rawCustom
            .split(",")
            .map((s) => s.trim().toLowerCase())
            .filter((s) => s && s.includes("@"));
          return {
            event_key: item.event_key,
            email_enabled: item.supports_email ? Boolean(item.email_enabled) : false,
            in_app_enabled: item.supports_in_app ? Boolean(item.in_app_enabled) : false,
            recipient_roles: item.recipient_roles || [],
            custom_emails: customEmails,
            ...(item.supports_schedule
              ? {
                  schedule_mode: item.schedule_mode || "auto",
                  schedule_day: item.schedule_day || "mon",
                  schedule_time: item.schedule_time || "09:00",
                }
              : {}),
          };
        }),
      };
      const res = await api.put("/admin/notification-settings", payload);
      const updated = res.data?.settings || settings;
      setSettings(updated);
      toast.success("Notification settings saved for this organization");
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Failed to save notification settings");
    } finally {
      setSaving(false);
    }
  };

  const handleTriggerWeekly = async () => {
    setTriggeringWeekly(true);
    try {
      const res = await api.post("/admin/notification-settings/weekly-dashboard/trigger");
      const { emails_sent = 0, in_app_sent = 0, skipped, dispatches = [] } = res.data || {};
      setLastDispatchResult({ emails_sent, in_app_sent, skipped, dispatches });
      if (skipped) {
        toast("Weekly dashboard is currently disabled for both Email and In-App.");
      } else {
        toast.success(`Weekly dashboard dispatched (${emails_sent} email(s), ${in_app_sent} in-app).`);
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Failed to send weekly dashboard");
    } finally {
      setTriggeringWeekly(false);
    }
  };

  if (loading) {
    return (
      <div className="bg-white border border-[#ece4ff] rounded-2xl p-8 text-center text-sm text-[#6b7280]">
        Loading notification settings...
      </div>
    );
  }

  // Group settings by category preserving order
  const categories = [];
  const byCategory = {};
  settings.forEach((item) => {
    if (!byCategory[item.category]) {
      byCategory[item.category] = [];
      categories.push(item.category);
    }
    byCategory[item.category].push(item);
  });

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="bg-white border border-[#ece4ff] rounded-2xl p-6 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 shadow-sm">
        <div>
          <h2 className="text-xl font-black text-[#111827] flex items-center gap-2">
            <Bell className="text-[#7c3aed]" size={22} />
            Notification & Email Settings
          </h2>
          <p className="text-xs text-[#6b7280] mt-1">
            Control which emails and in-app notifications are active for your organization, and choose who receives them.
          </p>
        </div>
        <button
          onClick={handleSave}
          disabled={saving}
          className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-[#7c3aed] hover:bg-[#6d28d9] text-white text-xs font-bold uppercase tracking-wider transition-colors disabled:opacity-60 cursor-pointer"
        >
          <Save size={15} />
          {saving ? "Saving..." : "Save Changes"}
        </button>
      </div>

      {/* Permanent Emails Notice */}
      <div className="bg-[#faf7ff] border border-[#e9d5ff] rounded-2xl p-4 flex items-start gap-3">
        <ShieldCheck className="text-[#7c3aed] shrink-0 mt-0.5" size={18} />
        <div className="text-xs text-[#4c1d95] leading-relaxed">
          <span className="font-bold">System-Critical Emails are always active:</span>{" "}
          Workspace Welcome, Employee Onboarding Invitations, New Employee Credentials, Password Resets, Temporary Passwords, External Candidate Invites, Offer Letters, and Offer Approval Alerts are permanently enabled so core workflows never break.
        </div>
      </div>

      {/* Category Groups */}
      {categories.map((cat) => (
        <div
          key={cat}
          className="bg-white border border-[#ece4ff] rounded-2xl overflow-hidden shadow-sm"
        >
          <div className="px-6 py-3.5 bg-[#faf7ff] border-b border-[#ece4ff]">
            <h3 className="text-xs font-black uppercase tracking-widest text-[#5b21b6]">
              {cat}
            </h3>
          </div>

          <div className="divide-y divide-[#f3f0ff]">
            {byCategory[cat].map((item) => (
              <div key={item.event_key} className="p-6 space-y-4">
                <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4">
                  <div className="space-y-1 max-w-2xl">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h4 className="text-sm font-bold text-[#111827]">{item.label}</h4>
                      {item.event_key === "weekly_attendance_dashboard" && (
                        <button
                          type="button"
                          onClick={handleTriggerWeekly}
                          disabled={triggeringWeekly}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#f3e8ff] hover:bg-[#e9d5ff] text-[#6d28d9] text-[11px] font-bold transition-colors disabled:opacity-60 cursor-pointer"
                        >
                          <Send size={12} />
                          {triggeringWeekly ? "Sending..." : "Send Now (Test)"}
                        </button>
                      )}
                    </div>
                    <p className="text-xs text-[#6b7280]">{item.description}</p>
                  </div>

                  {/* Channel Toggles */}
                  <div className="flex items-center gap-4 shrink-0">
                    {item.supports_email && (
                      <label className="inline-flex items-center gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={Boolean(item.email_enabled)}
                          onChange={() => toggleField(item.event_key, "email_enabled")}
                          className="w-4 h-4 accent-[#7c3aed] rounded cursor-pointer"
                        />
                        <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#374151]">
                          <Mail size={14} className="text-[#7c3aed]" />
                          Email
                        </span>
                      </label>
                    )}

                    {item.supports_in_app && (
                      <label className="inline-flex items-center gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={Boolean(item.in_app_enabled)}
                          onChange={() => toggleField(item.event_key, "in_app_enabled")}
                          className="w-4 h-4 accent-[#7c3aed] rounded cursor-pointer"
                        />
                        <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#374151]">
                          <Bell size={14} className="text-[#7c3aed]" />
                          In-App
                        </span>
                      </label>
                    )}
                  </div>
                </div>

                {/* Recipients & Custom Emails */}
                <div className="flex flex-col md:flex-row md:items-center gap-4 pt-1">
                  {item.allowed_recipient_roles?.length > 0 && (
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="inline-flex items-center gap-1 text-[11px] font-bold uppercase tracking-wider text-[#6b7280]">
                        <Users size={12} />
                        Send To:
                      </span>
                      {item.allowed_recipient_roles.map((role) => {
                        const active = (item.recipient_roles || []).includes(role);
                        return (
                          <button
                            key={role}
                            type="button"
                            onClick={() => toggleRecipientRole(item.event_key, role)}
                            className={`px-3 py-1 rounded-full text-xs font-semibold border transition-colors cursor-pointer ${
                              active
                                ? "bg-[#7c3aed] text-white border-[#7c3aed]"
                                : "bg-white text-[#4b5563] border-[#d1d5db] hover:border-[#7c3aed]"
                            }`}
                          >
                            {ROLE_LABELS[role] || role}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {item.supports_email && (
                    <div className="flex-1 min-w-[240px]">
                      <input
                        type="text"
                        value={customEmailDrafts[item.event_key] || ""}
                        onChange={(e) =>
                          setCustomEmailDrafts((prev) => ({
                            ...prev,
                            [item.event_key]: e.target.value,
                          }))
                        }
                        placeholder="Extra recipient emails (comma-separated, optional)"
                        className="w-full px-3 py-1.5 text-xs border border-[#e5e7eb] rounded-lg focus:outline-none focus:border-[#7c3aed]"
                      />
                    </div>
                  )}
                </div>

                {/* Auto / Manual Schedule Controls */}
                {item.supports_schedule && (
                  <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-[#f3f0ff]">
                    <span className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#6b7280]">
                      <Clock size={12} className="text-[#7c3aed]" />
                      Trigger Schedule:
                    </span>
                    <select
                      value={item.schedule_mode || "auto"}
                      onChange={(e) => updateField(item.event_key, "schedule_mode", e.target.value)}
                      className="px-3 py-1.5 text-xs font-semibold border border-[#e5e7eb] rounded-lg bg-white text-[#111827] focus:outline-none focus:border-[#7c3aed]"
                    >
                      <option value="auto">Automatic (Scheduled)</option>
                      <option value="manual">Manual Only</option>
                    </select>

                    {(item.schedule_mode || "auto") === "auto" && (
                      <>
                        <select
                          value={item.schedule_day || "mon"}
                          onChange={(e) => updateField(item.event_key, "schedule_day", e.target.value)}
                          className="px-3 py-1.5 text-xs font-semibold border border-[#e5e7eb] rounded-lg bg-white text-[#111827] focus:outline-none focus:border-[#7c3aed]"
                        >
                          {DAY_OPTIONS.map((d) => (
                            <option key={d.value} value={d.value}>
                              {d.label}
                            </option>
                          ))}
                        </select>
                        <div className="inline-flex items-center gap-1.5">
                          <input
                            type="time"
                            value={item.schedule_time || "09:00"}
                            onChange={(e) => updateField(item.event_key, "schedule_time", e.target.value)}
                            className="px-2.5 py-1.5 text-xs font-semibold border border-[#e5e7eb] rounded-lg bg-white text-[#111827] focus:outline-none focus:border-[#7c3aed]"
                          />
                          <span className="text-[11px] font-semibold text-[#6b7280]">IST</span>
                        </div>
                      </>
                    )}
                  </div>
                )}

                {item.event_key === "weekly_attendance_dashboard" && lastDispatchResult && (
                  <div className="mt-3 p-3.5 rounded-xl bg-[#f8fafc] border border-[#e2e8f0] space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold text-[#0f172a]">
                        Dispatched Recipients ({lastDispatchResult.emails_sent} email(s), {lastDispatchResult.in_app_sent} in-app)
                      </span>
                      <button
                        type="button"
                        onClick={() => setLastDispatchResult(null)}
                        className="text-[11px] font-semibold text-[#64748b] hover:text-[#0f172a] cursor-pointer"
                      >
                        Dismiss
                      </button>
                    </div>
                    {lastDispatchResult.dispatches?.length > 0 ? (
                      <div className="space-y-1.5 max-h-48 overflow-y-auto">
                        {lastDispatchResult.dispatches.map((d, dIdx) => (
                          <div key={dIdx} className="text-[11px] bg-white border border-[#e2e8f0] rounded-lg px-3 py-2 space-y-0.5">
                            <div className="font-bold text-[#5b21b6]">
                              {d.scope} &bull; {d.defaulters_count} defaulter(s)
                            </div>
                            <div className="text-[#334155]">
                              <span className="font-semibold">To:</span> {(d.to || []).join(", ") || "—"}
                            </div>
                            {d.cc?.length > 0 && (
                              <div className="text-[#475569]">
                                <span className="font-semibold">CC:</span> {d.cc.join(", ")}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="text-xs text-[#64748b]">No emails were sent (Email channel disabled or no matching recipients).</div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
