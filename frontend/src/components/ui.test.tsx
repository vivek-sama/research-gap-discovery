import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { Empty, ErrorState, Loading, SourceBadge, StatusBadge, safeExternal } from './ui';

it('error state shows the actual validation issue and a labeled retry action', () => {
  const html = renderToStaticMarkup(<ErrorState message="Every selected claim requires explicit approval." retry={() => {}}/>);
  expect(html).toContain('role="alert"'); expect(html).toContain('Every selected claim requires explicit approval.'); expect(html).toContain('Try again');
});
it('synthetic provenance remains prominent', () => {
  const html = renderToStaticMarkup(<SourceBadge source={{ id: 'test', label: 'Synthetic fixture', kind: 'synthetic', topic: 'Test', offline: true }}/>);
  expect(html).toContain('Synthetic demonstration'); expect(html).not.toContain('Real research');
});
it('Keep is labeled as a draft decision and missing analysis is honest', () => {
  expect(renderToStaticMarkup(<StatusBadge status="select"/>)).toContain('Kept in draft');
  expect(renderToStaticMarkup(<StatusBadge status="no_analysis"/>)).toContain('Analysis not available');
});
it('loading and empty states explain what is happening', () => {
  expect(renderToStaticMarkup(<Loading/>)).toContain('role="status"');
  expect(renderToStaticMarkup(<Empty title="No saved opportunities">Source comparisons are not available.</Empty>)).toContain('Source comparisons are not available.');
});
it('untrusted external links and content cannot inject markup', () => {
  expect(safeExternal('javascript:alert(1)')).toBeUndefined();
  expect(safeExternal('https://name:secret@example.org')).toBeUndefined();
  expect(safeExternal('https://doi.org/10.0000/test')).toBe('https://doi.org/10.0000/test');
  const html = renderToStaticMarkup(<ErrorState message={'<script>alert("fixture")</script>'}/>);
  expect(html).not.toContain('<script>'); expect(html).toContain('&lt;script&gt;');
});
