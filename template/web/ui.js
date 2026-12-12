// Side panel: one slider per parameter (moving one overrides it until Reset), Mic, Mesh, Reset.
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };

export function buildPanel(root, { params, overrides, state, mic }) {
  const rows = params.map((p) => {
    const row = el('label', 'row'), input = el('input'), out = el('output');
    Object.assign(input, { type: 'range', min: p.min, max: p.max, step: 0.01, value: p.def });
    input.oninput = () => { overrides[p.id] = +input.value; };
    row.append(el('span', 'name', p.label), input, out);
    root.append(row);
    return { p, row, input, out };
  });
  const gainRow = el('label', 'row'), gain = el('input');
  Object.assign(gain, { type: 'range', min: 1, max: 40, step: 0.5, value: mic.gain });
  gain.oninput = () => { mic.gain = +gain.value; };
  gainRow.append(el('span', 'name', 'Mic gain'), gain, el('output'));
  root.append(gainRow);

  const bar = el('div', 'bar'), micBtn = el('button', '', 'Mic'), meshBtn = el('button', '', 'Mesh'), resetBtn = el('button', '', 'Reset');
  const msg = el('div', 'err');
  micBtn.onclick = async () => {
    msg.textContent = '';
    if (mic.active) { mic.stop(); micBtn.classList.remove('on'); return; }
    try { await mic.start(); micBtn.classList.add('on'); }
    catch (e) { msg.textContent = `Mic unavailable: ${e.name === 'NotAllowedError' ? 'access denied' : e.message}`; }
  };
  meshBtn.onclick = () => meshBtn.classList.toggle('on', (state.mesh = !state.mesh));
  meshBtn.classList.toggle('on', state.mesh);
  resetBtn.onclick = () => { for (const k in overrides) delete overrides[k]; };
  bar.append(micBtn, meshBtn, resetBtn);
  root.append(bar, msg);

  return {
    sync(values) { // show live values; overridden rows keep the slider where the user put it
      for (const { p, row, input, out } of rows) {
        const overridden = p.id in overrides;
        if (!overridden) input.value = values[p.id];
        row.classList.toggle('on', overridden);
        out.textContent = (+values[p.id]).toFixed(2);
      }
    },
  };
}
