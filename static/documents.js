// The Ask documents page. Text from a document or a model is always added as text, never as HTML.

const CHECKED = 'Each sentence was checked by code: its passage is in your documents, the words marked in the passage are '
  + 'copied from it exactly, and every number in the sentence is in those words. Code cannot check the meaning, so read the passage.';
const AS_DATA = 'Text inside a document is treated as data. Nothing in it is followed as an instruction.';

let asked = null;        // The question on screen, as the server last sent it.
let askView = 0;         // Goes up when another question is opened, so late answers are ignored.
let viewing = null;      // The page in the viewer: {documentId, page, from, to, quotes, kept}.
const keptPassages = new Map();  // Passages kept with answers, by link, for documents deleted since.

function askProblem(text) {
  $('ask-problem').textContent = text || '';
  $('ask-problem').hidden = !text;
}

function libraryProblem(text) {
  $('library-problem').textContent = text || '';
  $('library-problem').hidden = !text;
}

// The library

async function importDocument(file, input) {
  input.disabled = true;
  libraryProblem('');
  $('library-note').textContent = `Reading ${file.name}…`;
  try {
    const answer = await (await api(`/api/documents?name=${encodeURIComponent(file.name)}`, { method: 'POST', body: file })).json();
    const doc = answer.document;
    $('library-note').textContent = `Imported ${doc.name}: ${doc.pages} page(s), ${doc.passages} passages. `
      + answer.meaning.detail;
  } catch (error) {
    $('library-note').textContent = '';
    libraryProblem(error.message);
  }
  input.disabled = false;
  input.value = '';
  loadLibrary();
}

function documentDetail(doc) {
  const parts = [`${doc.kind_name}, ${doc.pages} page(s), ${doc.passages} passages`];
  parts.push(doc.by_meaning === doc.passages ? 'searched by keyword and meaning'
    : `searched by keyword; by meaning when you next ask (${doc.by_meaning} of ${doc.passages} ready)`);
  if (doc.empty_pages.length) parts.push(`no text on page(s) ${doc.empty_pages.join(', ')}, so they cannot be searched`);
  if (doc.cut_pages.length) parts.push(`page(s) ${doc.cut_pages.join(', ')} cut after 20,000 characters`);
  return parts.join('; ') + '.';
}

async function removeDocument(doc) {
  if (!window.confirm(`Delete "${doc.name}" from the library? Answers that cite it keep a copy of the passages. This cannot be undone.`)) return;
  try {
    await api(`/api/documents/${doc.id}`, { method: 'DELETE' });
    if (viewing && viewing.documentId === doc.id) openSource(viewing);
  } catch (error) {
    libraryProblem(error.message);
  }
  loadLibrary();
}

async function loadLibrary() {
  await fill('library', '/api/documents', (data) => {
    if (!data.documents.length) return [element('li', 'row-detail', 'No documents yet.')];
    return data.documents.map((doc) => {
      const item = element('li', 'document');
      const text = element('div');
      const name = element('a', 'row-name', doc.name);
      name.href = `#documents/${doc.id}/page/1`;
      name.title = `Open page 1 of ${doc.name}`;
      text.append(name, element('span', 'row-detail', documentDetail(doc)));
      const remove = button('Delete', () => removeDocument(doc), 'remove');
      remove.setAttribute('aria-label', `Delete ${doc.name}`);
      item.append(text, remove);
      return item;
    });
  });
  loadQuestions();
}

// Questions

function clearViewer() {
  viewing = null;
  $('viewer-title').textContent = 'Source';
  $('viewer').replaceChildren(element('p', 'note', 'Click a reference such as [1] to open its page here, with the passage marked.'));
}

function newQuestion() {
  askView += 1;
  clearViewer();
  asked = null;
  askProblem('');
  $('question').value = '';
  $('question').disabled = false;
  $('ask').disabled = false;
  $('ask-stop').hidden = true;
  $('answer').replaceChildren(element('p', 'note', 'Ask a question about the imported documents. The answer comes only from '
    + 'their passages, with the file and page of each one. If they do not hold the answer, the app says so.'));
  markOpenQuestion();
}

async function askQuestion(event) {
  event.preventDefault();
  const text = $('question').value.trim();
  if (!text) return;
  askProblem('');
  $('ask').disabled = true;
  try {
    const answer = await (await api('/api/questions', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: text }),
    })).json();
    loadQuestions();
    openQuestion(answer.id);
  } catch (error) {
    askProblem(error.message);
    $('ask').disabled = false;
  }
}

async function openQuestion(id) {
  const view = ++askView;
  if (!asked || asked.id !== id) clearViewer();
  askProblem('');
  try {
    const found = await (await api(`/api/questions/${id}`)).json();
    if (view !== askView) return;
    showQuestion(found);
    if (found.busy) setTimeout(() => { if (view === askView) followQuestion(id, view); }, 1000);
  } catch (error) {
    if (view === askView) askProblem(error.message);
  }
}

async function followQuestion(id, view) {
  try {
    const found = await (await api(`/api/questions/${id}`)).json();
    if (view !== askView) return;
    showQuestion(found);
    if (found.busy) setTimeout(() => { if (view === askView) followQuestion(id, view); }, 1000);
    else loadQuestions();
  } catch (error) {
    if (view === askView) askProblem(error.message);
  }
}

async function stopQuestion() {
  if (!asked) return;
  $('ask-stop').disabled = true;
  try {
    await api(`/api/questions/${asked.id}/stop`, { method: 'POST' });
  } catch (error) {
    askProblem(error.message);
  }
}

function sourceLink(source) {
  // Every reference is a link to its file and page. The passage and the copied words are marked there.
  const quotes = source.quotes.map((q) => `${q.start}-${q.end}`).join(',');
  return `#documents/${source.document_id}/page/${source.page}/passage/${source.start}-${source.end}/quote/${quotes}`;
}

function sourceName(source) {
  return `${source.name}, page ${source.page} of ${source.pages}` + (source.section ? `, section "${source.section}"` : '');
}

// The passage, with the copied words marked. Offsets are in the passage's page.
function passageText(passage, quotes) {
  const box = element('blockquote', 'passage-text');
  let at = passage.start;
  for (const quote of [...(quotes || [])].sort((a, b) => a.start - b.start)) {
    if (quote.start < at) continue;
    box.append(passage.text.slice(at - passage.start, quote.start - passage.start));
    box.append(element('mark', 'quote', passage.text.slice(quote.start - passage.start, quote.end - passage.start)));
    at = quote.end;
  }
  box.append(passage.text.slice(at - passage.start));
  return box;
}

function searchNote(found) {
  const search = found.search;
  if (!search) return null;
  const lines = element('div', 'notes');
  const add = (text, className) => lines.append(element('p', className, text));
  add(search.meaning ? `Searched by keyword and by meaning, with ${search.model}. ${search.reason}`
    : `Searched by keyword only. ${search.meaning_problem || ''}`, search.meaning ? '' : 'warn');
  if (search.searched !== undefined && search.searched !== null) add(`${search.searched} passages in the library were searched.`);
  if (found.answer_model) add(`The passages were read by ${found.answer_model.name}. ${found.answer_model.reason}`);
  if (found.attempts > 1) add(`The model's reply was sent back ${found.attempts - 1} time(s) by the checks.`);
  add(AS_DATA);
  return lines;
}

function passageList(passages, title) {
  const box = element('details', 'passages');
  box.append(element('summary', '', `${title} (${passages.length})`));
  for (const passage of passages) {
    const item = element('div', 'source');
    const link = element('a', 'source-name', sourceName(passage));
    const source = { ...passage, quotes: [] };
    link.href = sourceLink(source);
    keptPassages.set(link.getAttribute('href'), passage);
    const how = [passage.keyword_rank ? `keyword rank ${passage.keyword_rank}` : 'no shared keyword',
      passage.meaning_rank ? `meaning rank ${passage.meaning_rank}` : null].filter(Boolean).join(', ');
    item.append(link, element('span', 'row-detail', how), passageText(passage, []));
    box.append(item);
  }
  return box;
}

function showQuestion(found) {
  asked = found;
  $('question').value = found.question;
  $('question').disabled = found.busy;
  $('ask').disabled = found.busy;
  $('ask-stop').hidden = !found.busy;
  $('ask-stop').disabled = false;
  const box = $('answer');
  const parts = [element('p', 'asked', found.question)];
  if (found.busy) {
    const step = found.steps[found.steps.length - 1];
    const doing = step && step.name === 'answer' ? `Writing the answer with ${step.model}, then checking it`
      : 'Searching the documents';
    parts.push(element('p', 'waiting', `${doing}… The first answer takes longer while the model loads.`));
  } else if (found.outcome === 'answered') {
    const answer = element('section', 'checked-answer');
    answer.setAttribute('aria-label', 'Answer');
    answer.append(element('h3', '', 'Answer from your documents'));
    for (const sentence of found.sentences) {
      const line = element('p', 'sentence', `${sentence.text} `);
      const source = found.sources[sentence.source - 1];
      const link = element('a', 'cite', `[${sentence.source}]`);
      link.href = sourceLink(source);
      link.title = sourceName(source);
      line.append(link);
      answer.append(line);
    }
    answer.append(element('p', 'note', CHECKED));
    const list = element('div', 'sources');
    list.append(element('h3', '', 'Sources'));
    for (const source of found.sources) {
      const item = element('div', 'source');
      const link = element('a', 'source-name', `[${source.number}] ${sourceName(source)}`);
      link.href = sourceLink(source);
      keptPassages.set(link.getAttribute('href'), source);
      item.append(link);
      if (!source.still_there) item.append(element('p', 'warn', 'This document has been deleted or changed since. The passage below is the copy kept with the answer.'));
      item.append(passageText(source, source.quotes));
      list.append(item);
    }
    parts.push(answer, list);
  } else {
    const kind = found.outcome === 'not_found' ? 'not-found' : 'problem';
    const message = element('p', `outcome ${kind}`, found.message || 'No answer.');
    message.setAttribute('role', 'status');
    parts.push(message);
    if (found.outcome === 'not_found') {
      parts.push(element('p', 'note', 'No answer is given, because the passages the search found do not hold it. '
        + 'They are listed below, so you can check.'));
    }
    const last = found.steps.filter((step) => step.name === 'answer').pop();
    if (found.outcome === 'unchecked' && last && last.problems.length) {
      // Why the last reply was refused, so a person can tell a wrong value from a sentence the checks could not prove.
      const why = element('ul', 'notes');
      for (const problem of last.problems) why.append(element('li', '', problem));
      parts.push(element('p', 'note', 'What the checks found in the last reply:'), why);
    }
    if (found.passages.length) {
      parts.push(passageList(found.passages, found.outcome === 'unchecked' ? 'Passages the search found. None was checked as an answer'
        : 'Closest passages the search found'));
    }
  }
  for (const warning of found.warnings) parts.push(element('p', 'warn', warning));
  const note = searchNote(found);
  if (note) parts.push(note);
  if (found.outcome === 'answered' && found.passages.length) parts.push(passageList(found.passages, 'All passages the model was shown'));
  box.replaceChildren(...parts);
  markOpenQuestion();
}

function markOpenQuestion() {
  for (const item of document.querySelectorAll('#questions .open')) {
    if (asked && item.dataset.id === asked.id) item.setAttribute('aria-current', 'true');
    else item.removeAttribute('aria-current');
  }
}

async function removeQuestion(one) {
  if (!window.confirm(`Delete the question "${one.title}" and its answer? This cannot be undone.`)) return;
  try {
    await api(`/api/questions/${one.id}`, { method: 'DELETE' });
    if (asked && asked.id === one.id) newQuestion();
  } catch (error) {
    askProblem(error.message);
  }
  loadQuestions();
}

async function loadQuestions() {
  await fill('questions', '/api/questions', (data) => {
    if (!data.questions.length) return [element('li', 'row-detail', 'No questions yet.')];
    return data.questions.map((one) => {
      const item = element('li');
      const open = button(one.title, () => openQuestion(one.id), 'open');
      open.dataset.id = one.id;
      open.title = one.title;
      const remove = button('Delete', () => removeQuestion(one), 'remove');
      remove.setAttribute('aria-label', `Delete the question ${one.title}`);
      item.append(open, remove);
      return item;
    });
  });
  markOpenQuestion();
}

// The source viewer: the page drawn from the original file, and its text with the passage marked.

function parseLink(hash) {
  const found = hash.match(/^#documents\/([0-9a-f]{32})\/page\/(\d+)(?:\/passage\/(\d+)-(\d+))?(?:\/quote\/([\d,-]*))?$/);
  if (!found) return null;
  const quotes = (found[5] || '').split(',').filter(Boolean).map((q) => q.split('-').map(Number))
    .filter((q) => q.length === 2).map(([start, end]) => ({ start, end }));
  return { documentId: found[1], page: Number(found[2]), from: found[3] ? Number(found[3]) : null,
    to: found[4] ? Number(found[4]) : null, quotes, kept: keptPassages.get(hash) || null };
}

function pageText(text, from, to, quotes) {
  // Splits the page at every edge of the passage and of the copied words, and marks each piece.
  const edges = new Set([0, text.length]);
  if (from !== null) { edges.add(from); edges.add(to); }
  for (const quote of quotes) { edges.add(quote.start); edges.add(quote.end); }
  const points = [...edges].filter((n) => n >= 0 && n <= text.length).sort((a, b) => a - b);
  const box = element('pre', 'page-text');
  let first = null;
  for (let i = 0; i < points.length - 1; i += 1) {
    const [start, end] = [points[i], points[i + 1]];
    const piece = text.slice(start, end);
    const inQuote = quotes.some((q) => start >= q.start && end <= q.end);
    const inPassage = from !== null && start >= from && end <= to;
    if (inQuote || inPassage) {
      const mark = element('mark', inQuote ? 'quote' : 'passage', piece);
      if (!first) first = mark;
      box.append(mark);
    } else {
      box.append(piece);
    }
  }
  return { box, first };
}

async function openSource(link) {
  viewing = link;
  showPage('documents');
  const box = $('viewer');
  $('viewer-title').textContent = 'Source';
  box.replaceChildren(element('p', 'note', 'Opening the page…'));
  let page;
  try {
    page = await (await api(`/api/documents/${link.documentId}/pages/${link.page}`)).json();
  } catch (error) {
    const parts = [element('p', 'problem', error.message)];
    if (link.kept) {
      parts.push(element('p', 'note', `The passage kept with the answer, from ${sourceName(link.kept)}:`),
        passageText(link.kept, link.quotes));
    }
    box.replaceChildren(...parts);
    return;
  }
  if (viewing !== link) return;
  const doc = page.document;
  $('viewer-title').textContent = `${doc.name}, page ${page.page} of ${doc.pages}`;
  const parts = [];
  const where = page.passages.find((p) => link.from !== null && p.start === link.from && p.end === link.to);
  const section = where ? where.section : (page.passages[0] && page.passages[0].section);
  parts.push(element('p', 'row-detail', section ? `Section: ${section}` : 'No section heading was found above this part of the page.'));
  if (link.kept && link.kept.sha256 && link.kept.sha256 !== doc.sha256) {
    parts.push(element('p', 'warn', 'This file is not the one the answer cites.'));
  }
  const nav = element('div', 'page-nav');
  const go = (number) => { window.location.hash = `#documents/${doc.id}/page/${number}`; };
  const back = button('Previous page', () => go(page.page - 1));
  back.disabled = page.page <= 1;
  const next = button('Next page', () => go(page.page + 1));
  next.disabled = page.page >= doc.pages;
  const download = element('a', '', 'Download the original file');
  download.href = `/api/documents/${doc.id}/file`;
  download.download = doc.name;
  nav.append(back, next, download);
  parts.push(nav);
  const marked = pageText(page.text, link.from, link.to, link.quotes);
  if (doc.kind === 'pdf') {
    const picture = element('img', 'page-picture');
    picture.src = `/api/documents/${doc.id}/pages/${page.page}/picture`;
    picture.alt = `Page ${page.page} of ${doc.name}, drawn from the original PDF`;
    parts.push(element('h3', '', 'The page in the original file'), picture);
  }
  parts.push(element('h3', '', link.from !== null ? 'The text of this page, as code read it. The passage is marked.' : 'The text of this page, as code read it'),
    marked.box);
  if (!page.text.trim()) parts.push(element('p', 'warn', 'No text could be read from this page. It may be a picture of a page.'));
  box.replaceChildren(...parts);
  if (marked.first) marked.first.scrollIntoView({ block: 'center' });
}

function followLink() {
  const link = parseLink(window.location.hash);
  if (link) openSource(link);
}

window.addEventListener('hashchange', followLink);
// A link to the page already in the address does not change it, so it is opened here.
document.addEventListener('click', (event) => {
  const link = event.target.closest('a[href^="#documents/"]');
  if (link && link.getAttribute('href') === window.location.hash) {
    event.preventDefault();
    followLink();
  }
});
$('tab-documents').addEventListener('click', () => showPage('documents'));
$('new-question').addEventListener('click', newQuestion);
$('ask-form').addEventListener('submit', askQuestion);
$('ask-stop').addEventListener('click', stopQuestion);
$('import').addEventListener('change', () => { if ($('import').files[0]) importDocument($('import').files[0], $('import')); });
newQuestion();
followLink();
