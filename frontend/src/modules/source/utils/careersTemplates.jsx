import React from 'react';

export const CAREERS_TEMPLATES = [
  {
    id: 'mosaic',
    name: 'Editorial Mosaic',
    tagline: 'Photo collage hero + staggered pastel values',
    recommendedAccent: '#7c3aed',
    badge: 'Default',
  },
  {
    id: 'minimal',
    name: 'Executive Minimal',
    tagline: 'Centered typography + crisp 4-column values',
    recommendedAccent: '#0f172a',
    badge: 'Minimal',
  },
  {
    id: 'gradient',
    name: 'Tech Gradient',
    tagline: 'Deep dark hero + search bar + 2-col role cards',
    recommendedAccent: '#6d28d9',
    badge: 'Bold SaaS',
  },
  {
    id: 'split',
    name: 'Split Showcase',
    tagline: '50/50 studio feature + outlined value cards',
    recommendedAccent: '#2563eb',
    badge: 'Magazine',
  },
  {
    id: 'board',
    name: 'Direct Job Board',
    tagline: 'Compact banner + immediate 2-col open roles',
    recommendedAccent: '#059669',
    badge: 'Fast Apply',
  },
];

export const DEFAULT_CAREERS_BRANDING = {
  template: 'mosaic',
  brand_name: '',
  logo_url: '',
  accent_color: '#7c3aed',
  hero_title: "We See Your Potential,\nLet's Discover It Together",
  hero_accent: 'grow on a goal-driven path with us',
  hero_subtitle:
    'We are seeking committed professionals who are enthusiastic about helping us achieve our goal-driven path to success, embrace responsibility, and value open communication.',
  cta_text: 'See open positions',
  show_values_section: true,
  values_heading: 'Our values',
  values_subheading: 'What we love and stand for every day',
  values: [
    {
      title: 'Goal-driven path',
      paragraphs: [
        'We want the best outcomes for our customers, our products, and each other.',
        'Every teammate understands the mission and how their craft drives measurable success.',
        'Clarity keeps us aligned, energetic, and focused on results that matter.',
      ],
    },
    {
      title: 'Open communication',
      paragraphs: [
        'We are open as a team and transparent in how we build and collaborate.',
        "We don't put walls up — honest feedback flows freely across every role.",
        'We become better when we share context, ideas, and diverse viewpoints.',
      ],
    },
    {
      title: 'Embrace responsibility',
      paragraphs: [
        'We act like owners from day one.',
        "Let's empower each other to make smart decisions with confidence.",
        'When we see something that needs improvement, we step up and lead the fix.',
      ],
    },
    {
      title: 'Discover your potential',
      paragraphs: [
        'We see capability beyond a resume and invest in people ready to grow.',
        'Through mentorship and high-impact projects, we unlock your best work together.',
      ],
    },
  ],
  show_powered_by: true,
};

/**
 * Miniature layout thumbnail showing the exact structural arrangement of each template.
 */
export function TemplateMiniPreview({ templateId, accent = '#7c3aed' }) {
  const color = /^#[0-9a-fA-F]{6}$/.test(accent) ? accent : '#7c3aed';

  if (templateId === 'minimal') {
    return (
      <div className="w-full h-24 rounded-lg bg-white border border-gray-200 p-2 flex flex-col justify-between overflow-hidden">
        <div className="flex items-center justify-between border-b border-gray-100 pb-1">
          <div className="w-8 h-1.5 rounded bg-gray-800" />
          <div className="w-8 h-2 rounded" style={{ backgroundColor: color }} />
        </div>
        <div className="flex flex-col items-center gap-1 my-1">
          <div className="w-20 h-2 rounded bg-gray-800" />
          <div className="w-16 h-1.5 rounded bg-gray-300" />
        </div>
        <div className="grid grid-cols-4 gap-1 border-t border-gray-100 pt-1.5">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-3 rounded-xs bg-gray-100 border-t-2" style={{ borderColor: color }} />
          ))}
        </div>
      </div>
    );
  }

  if (templateId === 'gradient') {
    return (
      <div className="w-full h-24 rounded-lg bg-slate-50 border border-gray-200 overflow-hidden flex flex-col">
        <div
          className="px-2.5 py-2.5 flex flex-col gap-1"
          style={{ background: `linear-gradient(135deg, #0f172a 0%, ${color} 100%)` }}
        >
          <div className="w-16 h-2 rounded bg-white/90" />
          <div className="w-24 h-1 rounded bg-white/50" />
          <div className="mt-1 h-2.5 w-full rounded bg-white/95" />
        </div>
        <div className="grid grid-cols-2 gap-1.5 p-2 flex-1">
          <div className="rounded bg-white border border-gray-200" />
          <div className="rounded bg-white border border-gray-200" />
        </div>
      </div>
    );
  }

  if (templateId === 'split') {
    return (
      <div className="w-full h-24 rounded-lg bg-white border border-gray-200 p-2 flex flex-col justify-between overflow-hidden">
        <div className="grid grid-cols-2 gap-2 flex-1 items-center">
          <div className="space-y-1">
            <div className="w-12 h-2 rounded bg-gray-800" />
            <div className="w-14 h-1 rounded bg-gray-300" />
            <div className="w-9 h-2.5 rounded" style={{ backgroundColor: color }} />
          </div>
          <div
            className="h-12 rounded-md border"
            style={{ backgroundColor: `${color}18`, borderColor: `${color}40` }}
          />
        </div>
        <div className="grid grid-cols-2 gap-1.5 pt-1.5">
          <div className="h-3 rounded bg-gray-50 border-l-2 border-gray-200" style={{ borderLeftColor: color }} />
          <div className="h-3 rounded bg-gray-50 border-l-2 border-gray-200" style={{ borderLeftColor: color }} />
        </div>
      </div>
    );
  }

  if (templateId === 'board') {
    return (
      <div className="w-full h-24 rounded-lg bg-slate-50 border border-gray-200 p-2 flex flex-col gap-1.5 overflow-hidden">
        <div className="rounded-md bg-white border border-gray-200 px-2 py-1.5 flex items-center justify-between">
          <div className="w-14 h-2 rounded bg-gray-800" />
          <div className="w-8 h-2 rounded" style={{ backgroundColor: color }} />
        </div>
        <div className="h-2.5 w-full rounded bg-white border border-gray-200" />
        <div className="grid grid-cols-2 gap-1.5 flex-1">
          <div className="rounded bg-white border border-gray-200" />
          <div className="rounded bg-white border border-gray-200" />
        </div>
      </div>
    );
  }

  // Default: mosaic
  return (
    <div className="w-full h-24 rounded-lg bg-white border border-gray-200 p-2 flex flex-col justify-between overflow-hidden">
      <div className="grid grid-cols-2 gap-2 items-center">
        <div className="space-y-1">
          <div className="w-14 h-2 rounded bg-gray-800" />
          <div className="w-10 h-1.5 rounded" style={{ backgroundColor: `${color}80` }} />
          <div className="w-9 h-2 rounded" style={{ backgroundColor: color }} />
        </div>
        <div className="grid grid-cols-3 gap-1 items-center">
          <div className="h-5 rounded bg-violet-100" />
          <div className="space-y-1">
            <div className="h-6 rounded bg-slate-200" />
            <div className="h-3 rounded bg-slate-100" />
          </div>
          <div className="space-y-1">
            <div className="h-3 rounded bg-slate-100" />
            <div className="h-6 rounded bg-violet-100" />
          </div>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-1.5 pt-1">
        <div className="h-3 rounded" style={{ backgroundColor: `${color}15` }} />
        <div className="h-3 rounded" style={{ backgroundColor: `${color}22` }} />
      </div>
    </div>
  );
}
