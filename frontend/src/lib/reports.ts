import type { Report } from '../types';

export const reportKind = { technical: 'Technical evaluation', synthetic: 'Synthetic demonstration', research: 'Research report' };
export const reportDate = (value: string) => Number.isNaN(new Date(value).getTime()) ? 'Date not recorded' : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(value));

export function reportGroups(reports: Report[]) {
  const groups = new Map<string, Report[]>();
  for (const report of reports) {
    const key = report.source.id + ':' + report.report_kind + ':' + report.history_group;
    groups.set(key, [...(groups.get(key) || []), report]);
  }
  return [...groups.entries()].map(([key, versions]) => {
    const ordered = [...versions].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || a.report_id.localeCompare(b.report_id));
    return { key, latest: ordered[0], older: ordered.slice(1) };
  }).sort((a, b) => Date.parse(b.latest.created_at) - Date.parse(a.latest.created_at));
}
