// Auto mode on the start sheet (explore.py): the AI decides every kind of decision, nothing stops for review, and after
// answering the question it explores what else the data show within the lab's budget (Settings: Auto mode steps and
// time), adding an "Also found" section to the report (exploratory, every number a cited stored value). The sheet
// sends mode "auto" with Start; the experiment page's three-way switch (Auto / With the AI / By hand) sends the same.
import { icon } from './icons.js';

export function autoHtml(S, esc) {
  if (S.decide === 'manual') return '';
  return `<label class="ss-auto ${S.auto ? 'on' : ''}"><input type="checkbox" data-ss-auto ${S.auto ? 'checked' : ''}>
    <span>${icon('search', 14)}<b>Auto</b> ${esc('the AI decides everything without stopping, then explores what else the data show and adds “Also found” to the report (exploratory; every number a stored value).')}</span></label>`;
}
