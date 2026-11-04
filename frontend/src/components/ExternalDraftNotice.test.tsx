import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { ExternalDraftNotice } from './ExternalDraftNotice';
import { StatusBadge } from './ui';
import type { Bundle } from '../types';

it('external provenance cannot imply automated completion or approval', () => {
  const bundle = { provenance: { kind: 'external_chatgpt_draft', label: 'External draft' } } as Bundle;
  const html = renderToStaticMarkup(<ExternalDraftNotice bundle={bundle}/>);
  expect(html).toContain('External ChatGPT-assisted draft');
  expect(html).toContain('Keep and Save Draft do not approve findings');
  expect(html).toContain('Literature verification remains pending');
  expect(renderToStaticMarkup(<StatusBadge status="external_draft"/>)).toContain('External ChatGPT draft');
});
it('quarantined interpretations are visible as excluded originals and escaped', () => {
  const bundle = { provenance: { kind: 'external_chatgpt_draft', label: 'External draft' }, quarantined_claims: [
    { claim_id: 'bad', reason: 'Quote not located', original: { text: '<script>unsafe</script>', evidence: [{ quote: 'Absent quote', page_number: 33 }] } },
  ] } as Bundle;
  const html = renderToStaticMarkup(<ExternalDraftNotice bundle={bundle}/>);
  expect(html).toContain('quotation validation failed');
  expect(html).toContain('cannot be selected or approved');
  expect(html).toContain('physical PDF page 33');
  expect(html).not.toContain('<script>');
});
it('legacy sources do not acquire external AI provenance', () => {
  expect(renderToStaticMarkup(<ExternalDraftNotice bundle={{} as Bundle}/>)).toBe('');
});
