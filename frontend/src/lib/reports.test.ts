import { expect, it } from 'vitest';
import { reportDate, reportGroups } from './reports';
import type { Report } from '../types';

const saved = (id: string, created: string, changes: Partial<Report> = {}): Report => ({
  report_id: id, created_at: created, source: { id: 'synthetic-source', label: 'Synthetic fixture', kind: 'synthetic', offline: true, topic: 'Synthetic topic' },
  topic: 'Synthetic topic', paper_count: 2, has_excel: false, html_url: '/synthetic-export', excel_url: null,
  title: 'Synthetic report', report_kind: 'synthetic', review_status: 'Research review in progress', approved_questions: 0,
  question_formulations: 5, viewer_url: '#/reports/' + id, history_group: 'same-papers', content_signature: 'same-content', ...changes,
});
it('shows latest first and retains every older snapshot under history', () => {
  const input = [saved('old', '2026-11-03T08:00:01Z'), saved('latest', '2026-11-03T08:00:03Z'), saved('middle', '2026-11-03T08:00:02Z')];
  const before = structuredClone(input);
  const groups = reportGroups(input);
  expect(groups).toHaveLength(1); expect(groups[0].latest.report_id).toBe('latest');
  expect(groups[0].older.map(r => r.report_id)).toEqual(['middle', 'old']);
  expect(input).toEqual(before);
});
it('does not mix source workspaces or technical and research report kinds', () => {
  const base = saved('one', '2026-11-03T08:00:01Z');
  expect(reportGroups([base, { ...base, report_id: 'two', report_kind: 'research' },
    { ...base, report_id: 'three', source: { ...base.source, id: 'other-workspace' } }])).toHaveLength(3);
});
it('keeps changed content as a version, instead of deleting it as a duplicate', () => {
  const input = [saved('old', '2026-11-03T08:00:01Z'), saved('new', '2026-11-03T08:00:03Z', { content_signature: 'new-review', approved_questions: 1 })];
  const group = reportGroups(input)[0];
  expect(group.older).toHaveLength(1);
  expect(group.latest.content_signature).not.toBe(group.older[0].content_signature);
});
it('formats meaningful dates including time and handles missing historical dates', () => {
  expect(reportDate('2026-11-03T08:00:01Z')).toContain('2026');
  expect(reportDate('not-a-date')).toBe('Date not recorded');
  expect(reportGroups([])).toEqual([]);
});
