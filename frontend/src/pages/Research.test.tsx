import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { QuestionDetails } from './Research';
import type { SessionQuestion } from '../lib/sessions';

it('question overview preserves provisional context and escapes saved content', () => {
  const q = { question: 'SYNTHETIC question <script>unsafe</script>', relationship: { text: 'Synthetic reason' },
    established: { text: 'Synthetic scoped finding' }, unanswered: { text: 'Synthetic uncertainty' },
    methodology: 'Synthetic proposed method', data_requirements: 'Unverified dataset', feasibility_reason: 'Access not confirmed', uncertainty: 'Not literature verified' } as SessionQuestion;
  const html = renderToStaticMarkup(<QuestionDetails question={q} onClose={() => {}}/>);
  expect(html).toContain('Provisional'); expect(html).toContain('literature verification pending');
  expect(html).toContain('Supporting Papers'); expect(html).toContain('Evidence');
  expect(html).toContain('What remains unanswered in this material'); expect(html).toContain('Synthetic scoped finding');
  expect(html).not.toContain('<script>'); expect(html).not.toContain('Verified novel');
});
