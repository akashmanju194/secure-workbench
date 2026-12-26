// Local document templates. Drafts and exports belong to the job record.
const packEditor = (() => {
  const body = $('pack-body');
  const message = $('pack-message');
  const issue = $('pack-error');
  let catalog, openId, pending = false, dirty = false, generation = 0;

  function field(label, control) {
    const box = element('label', 'pack-field');
    box.append(element('span', '', label), control);
    return box;
  }
  function error(text = '') {
    issue.textContent = text;
    issue.hidden = !text;
  }
  function leave() {
    return !pending && (!dirty || window.confirm('Discard unsaved changes to this draft?'));
  }
  async function post(path, data) {
    return (await api('/api/packs' + path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
    })).json();
  }
  function formFor(action, caption) {
    const form = element('form', 'pack-form');
    const submit = element('button', 'primary', caption);
    submit.type = 'submit';
    form.addEventListener('input', () => { dirty = true; });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (pending) return;
      pending = true;
      error();
      const request = action(form);
      const controls = [...form.elements].filter(el => !el.disabled);
      controls.forEach(el => { el.disabled = true; });
      try {
        await request;
      } catch (e) {
        error(e.message);
        issue.scrollIntoView({ block: 'center' });
      } finally {
        controls.forEach(el => { el.disabled = false; });
        pending = false;
      }
    });
    return { form, submit };
  }
  function metadata(values) {
    const fields = element('div', 'fields');
    for (const [key, name] of Object.entries({title: 'Title', author: 'Author', college: 'College', course: 'Course'})) {
      const input = element('input');
      input.name = key;
      input.maxLength = 100;
      input.value = values[key] || '';
      input.placeholder = key === 'title' ? 'Use source title' : 'Optional';
      fields.append(field(name, input));
    }
    return fields;
  }
  function reset(title, id = null) {
    openId = id;
    $('pack-title').textContent = title;
    body.replaceChildren();
    dirty = false;
    error();
    message.textContent = catalog.automated ? 'Automated test. No person approves these files.' : '';
    for (const item of $('pack-history').querySelectorAll('.open')) {
      if (item.dataset.id === id) item.setAttribute('aria-current', 'true');
      else item.removeAttribute('aria-current');
    }
  }
  function create(sourceId = '', packId = 'college-report') {
    reset('Create files');
    const { form, submit } = formFor(async current => {
      const data = Object.fromEntries(new FormData(current));
      if (!data.source_id) delete data.source_id;
      const draft = await post('/preview', data);
      edit(draft);
      await refresh();
    }, 'Preview draft');
    const picker = element('div', 'pack-choices');
    const source = element('select');
    source.name = 'source_id';
    source.add(new Option('Type or paste notes', ''));
    for (const item of catalog.sources) {
      source.add(new Option((item.kind === 'question' ? 'Answer · ' : 'Inspection · ') + item.title, item.id));
    }
    source.value = sourceId;
    const notes = element('textarea');
    notes.name = 'notes';
    notes.maxLength = 12000;
    notes.rows = 6;
    const noteField = field('Notes', notes);
    const updateSource = () => {
      noteField.hidden = notes.disabled = Boolean(source.value);
      notes.required = !source.value;
    };
    source.addEventListener('change', updateSource);
    updateSource();
    if (sourceId && !source.value) error('This source is unavailable. Choose a different source.');
    function hint() {
      notes.placeholder = form.elements.pack.value === 'college-report'
        ? 'Enter one fact per line. Start lines with Objective, Method, Findings or Conclusion followed by a colon to fill those sections.'
        : 'Enter one fact per line. Use short sentences for quiz questions.';
    }
    for (const pack of catalog.packs) {
      const label = element('label', 'pack-choice');
      const radio = element('input');
      radio.type = 'radio';
      radio.name = 'pack';
      radio.required = true;
      radio.value = pack.id;
      radio.checked = pack.id === packId;
      radio.addEventListener('change', hint);
      label.append(radio, element('span', 'filetype', pack.format.toUpperCase()), element('strong', '', pack.name),
        element('span', 'row-detail', pack.detail));
      picker.append(label);
    }
    form.append(picker, field('Source', source), noteField, metadata({}),
      element('p', 'row-detail', 'The template uses your source directly. Review and edit the draft before you export.'), submit);
    body.append(form);
    hint();
  }
  function practice(cards) {
    const box = element('details', 'practice');
    box.append(element('summary', '', 'Practise from the original source · ' + cards.length + ' questions'));
    for (const card of cards) {
      const feedback = element('p', 'note');
      feedback.setAttribute('role', 'status');
      const group = element('div', 'answer');
      const mark = ok => { feedback.textContent = ok ? 'Correct' : 'Try again'; };
      if (card.choices.length) {
        card.choices.forEach((choice, index) => group.append(button(choice, () => mark(index === card.answer))));
      } else {
        const input = element('input');
        input.setAttribute('aria-label', card.question);
        group.append(input, button('Check', () => mark(input.value.trim().toLowerCase() === card.solution.toLowerCase())));
      }
      group.append(button('Reveal answer', () => { feedback.textContent = card.solution; }, 'remove'));
      box.append(element('p', '', card.question), group, feedback);
    }
    return box;
  }
  function edit(draft) {
    reset('Review draft', draft.id);
    body.append(element('p', 'note', draft.source), element('p', 'note', draft.notice));
    if (draft.quiz?.length) body.append(practice(draft.quiz));
    const { form, submit } = formFor(async current => {
      const data = Object.fromEntries(new FormData(current));
      data.sections = [...current.querySelectorAll('textarea')].map((t, i) =>
        ({heading: draft.sections[i].heading, text: t.value}));
      const job = await post('/' + draft.id + '/approve', { ...data, approved: true });
      finished(job);
      await refresh();
    }, (catalog.automated ? 'Test export · ' : 'Approve and create ') + draft.format.toUpperCase());
    form.append(metadata(draft));
    for (const section of draft.sections) {
      const area = element('textarea');
      area.value = section.text;
      area.rows = Math.max(2, Math.min(10, section.text.split('\n').length + Math.ceil(section.text.length / 80)));
      const label = field(section.heading, area);
      if ((draft.locked || []).includes(section.heading)) {
        // The quiz, its answer key and the practice above come from the same cards, so they change only together.
        area.readOnly = true;
        label.append(element('span', 'note', 'Made together with ' +
          draft.locked.filter(h => h !== section.heading).join(' and ') +
          ' and the practice above. To change it, change the notes and make a new preview.'));
      }
      form.append(label);
    }
    const refs = element('ul', 'pack-refs');
    for (const ref of draft.references || []) refs.append(element('li', '', ref));
    form.append(element('h3', '', 'Sources'), refs, element('p', 'note',
      'Check the wording, figures and references. Changes to these fields are only saved on export.'), submit);
    body.append(form);
    $('pack-title').scrollIntoView({block:'nearest'});
  }
  function finished(item) {
    reset(item.title, item.id);
    const link = element('a', 'download-link', 'Download ' + item.format.toUpperCase());
    link.href = item.download;
    link.download = '';
    body.append(element('p', 'note', 'Your file is saved on this computer.'), link);
  }
  async function open(item) {
    if (!leave()) return;
    const token = ++generation;
    try {
      if (item.download) return finished(item);
      const draft = await (await api('/api/packs/' + item.id)).json();
      if (generation === token) edit(draft);
    } catch (e) { error(e.message); }
  }
  async function remove(item) {
    if (pending || !window.confirm('Delete “' + item.title + '” and its saved content?')) return;
    try {
      await api('/api/packs/' + item.id, {method: 'DELETE'});
      if (openId === item.id) create();
      await refresh();
    } catch (e) { error(e.message); }
  }
  async function refresh(fresh = false, sourceId, packId) {
    const token = ++generation;
    try {
      const data = await (await api('/api/packs')).json();
      if (token !== generation) return;
      catalog = data;
      const items = data.jobs.map(item => {
        const li = element('li');
        const link = button(item.title, () => open(item), 'open');
        link.dataset.id = item.id;
        link.append(element('span', 'row-detail', item.download ? item.format.toUpperCase() : 'Draft'));
        if (openId === item.id) link.setAttribute('aria-current', 'true');
        const del = button('Delete', () => remove(item), 'remove');
        del.setAttribute('aria-label', 'Delete ' + item.title);
        li.append(link, del);
        return li;
      });
      $('pack-history').replaceChildren(...(items.length ? items : [element('li', 'row-detail', 'No files yet.')]));
      if (fresh || !body.childElementCount || (!dirty && !openId)) create(sourceId, packId);
      else if (!openId) {
        // Keep typed notes and the current choice when returning from a new inspection.
        const source = body.querySelector('select[name=source_id]');
        const selected = source.value;
        source.options.length = 1;
        for (const item of data.sources) {
          source.add(new Option((item.kind === 'question' ? 'Answer · ' : 'Inspection · ') + item.title, item.id));
        }
        source.value = selected;
        if (selected && !source.value) {
          source.value = '';
          source.dispatchEvent(new Event('change'));
          error('The saved source is unavailable. Choose another source.');
        }
      }
    } catch (e) { error(e.message); }
  }
  $('pack-new').addEventListener('click', () => { if (leave()) refresh(true); });
  return { refresh, leave };
})();
function showPacks() { packEditor.refresh(); }
function startPackFrom(id, pack) {
  if (!packEditor.leave()) return;
  showPage('packs');
  packEditor.refresh(true, id, pack);
}
