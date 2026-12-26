// The page shows only what the server says. Text from a model is always added as text, never as HTML.

const $ = (id) => document.getElementById(id);
const UNVERIFIED = 'Unverified: written by the model from memory. No source or calculation was checked.';

let chatId = null;      // The open chat. Empty for a new one.
let running = null;     // The reply being written in the open chat, as {id}. Empty when there is none.
let sending = null;     // The message on its way, until its reply begins. Only its own send() may clear it.
let opening = 0;        // Goes up each time a chat is asked for, so only the last one opens.
let view = 0;           // Goes up when another chat is opened, so late events are ignored.
const drafts = new Map();  // Text typed but not sent in the chats that are not open, by slot.
let newSlot = {};       // The slot of a new chat. Once its message is on the way, the next new chat gets another.
let slot = newSlot;     // The slot of the chat on screen: its id, or an object for a new one.

function element(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

async function api(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error('The app is not answering. Check that it is still running.');
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : `The app reported a problem (status ${response.status}).`);
  }
  return response;
}

function showProblem(text) {
  $('problem').textContent = text || '';
  $('problem').hidden = !text;
}

// Messages

// Shows code blocks, headings, bold and inline code. Everything else stays as typed.
function formatted(text) {
  const box = element('div', 'text');
  text.split(/^```.*$/m).forEach((part, index) => {
    if (index % 2) {
      box.append(element('pre', '', part.replace(/^\n|\n$/g, '')));
      return;
    }
    for (const line of part.replace(/^\n+|\n+$/g, '').split('\n')) {
      const heading = line.match(/^#{1,6}\s+(.*)/);
      const row = element('div', heading ? 'line heading' : 'line');
      for (const piece of (heading ? heading[1] : line).split(/(\*\*[^*]+\*\*|`[^`]+`)/)) {
        if (/^\*\*[^*]+\*\*$/.test(piece)) row.append(element('strong', '', piece.slice(2, -2)));
        else if (/^`[^`]+`$/.test(piece)) row.append(element('code', '', piece.slice(1, -1)));
        else row.append(piece);
      }
      box.append(row);
    }
  });
  return box;
}

function seconds(nanoseconds) {
  return (nanoseconds / 1e9).toFixed(1);
}

function notes(step) {
  const list = element('div', 'notes');
  const add = (text, className) => list.append(element('p', className, text));
  if (step.state === 'stopped') add('You stopped this reply, so it is not complete.', 'warn');
  if (step.state === 'failed') add(`No complete answer. ${step.error}`, 'warn');
  if (step.details.cut_off) add('This reply reached its length limit, so the end is missing.', 'warn');
  if (step.details.left_out) add(`The oldest part of this chat did not fit, so the model did not see it (questions with their replies: ${step.details.left_out}).`, 'warn');
  if (step.result) add(step.details.task === 'summary'
    ? 'Unverified summary. Check against the original. Later chat messages exclude both the pasted text and this summary.' : UNVERIFIED);
  add(`Model: ${step.model_name}. ${step.model_reason}`);
  const stats = step.details.stats;
  if (stats && stats.eval_duration) {
    add(`${stats.eval_count} tokens in ${seconds(stats.total_duration)} s, `
      + `${(stats.eval_count / (stats.eval_duration / 1e9)).toFixed(1)} tokens a second.`);
  }
  return list;
}

// Adds a question and its reply, and returns a function that redraws the reply.
function addStep(step) {
  $('messages').append(element('div', 'question', step.input));
  const reply = element('article', 'reply');
  $('messages').append(reply);
  const draw = (current) => {
    const box = $('messages');
    const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    reply.replaceChildren();
    if (current.result) reply.append(formatted(current.result));
    if (current.state === 'running') {
      reply.append(element('p', 'waiting', current.result ? 'Writing…' : `Waiting for ${current.model_name}. The first reply takes longer while the model loads.`));
      const note = element('div', 'notes');
      if (current.result) note.append(element('p', '', UNVERIFIED));
      note.append(element('p', '', `Model: ${current.model_name}. ${current.model_reason}`));
      reply.append(note);
    } else {
      reply.append(notes(current));
    }
    if (atEnd) box.scrollTop = box.scrollHeight;
  };
  draw(step);
  $('messages').scrollTop = $('messages').scrollHeight;
  return draw;
}

function setRunning(step) {
  running = step ? { id: step.id } : null;
  $('stop').hidden = !running;
  $('stop').disabled = false;
  updateSend();
}

function updateSend() {
  $('send').disabled = Boolean(running || sending);
}

// Puts another chat on screen, with no messages yet. Each chat keeps its own unsent text.
function showChat(id, title) {
  drafts.set(slot, $('prompt').value);
  chatId = id;
  slot = id || newSlot;
  $('prompt').value = drafts.get(slot) || '';
  drafts.delete(slot);
  view += 1;
  opening += 1;
  setRunning(null);
  showProblem('');
  $('chat-title').textContent = title;
  $('messages').replaceChildren();
}

function newChat() {
  showChat(null, 'New chat');
  const empty = element('div', 'empty');
  const actions = element('div', 'shortcuts');
  for (const [page, title, detail] of [
    ['inspection', 'Start an inspection', 'Scan, Excel or gauge CSV'],
    ['documents', 'Ask documents', 'Check answers against the page'],
    ['code', 'Code and test', 'Calculate a thickness trend'],
    ['packs', 'Create files', 'Reports, slides and quizzes']
  ]) {
    const action = element('button');
    action.type = 'button';
    action.append(element('strong', '', title), element('span', 'row-detail', detail));
    action.addEventListener('click', () => showPage(page));
    actions.append(action);
  }
  empty.append(element('p', 'kicker', 'LOCAL WORKSPACE'), element('p', 'empty-title', 'What are you working on?'),
    element('p', '', 'Start a workflow or chat with a model on this computer.'), actions);
  $('messages').append(empty);
  markOpenChat();
  $('prompt').focus();
}

async function openChat(id) {
  const request = ++opening;
  try {
    const chat = await (await api(`/api/chats/${id}`)).json();
    if (request !== opening) return;
    showChat(id, chat.title);
    markOpenChat();
    for (const step of chat.steps) {
      const draw = addStep(step);
      if (step.state === 'running') waitFor(step, draw);
    }
  } catch (error) {
    if (request === opening) showProblem(error.message);
  }
}

// Used when a chat is opened while its reply is still being written.
async function waitFor(step, draw) {
  const thisView = view;
  const thisChat = chatId;
  setRunning(step);
  while (true) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    if (thisView !== view) return;
    try {
      const chat = await (await api(`/api/chats/${thisChat}`)).json();
      const latest = chat.steps.find((s) => s.id === step.id);
      if (thisView !== view) return;
      if (latest.state !== 'running') {
        draw(latest);
        setRunning(null);
        return;
      }
    } catch (error) {
      if (thisView === view) showProblem(error.message);
    }
  }
}

async function send(event) {
  event.preventDefault();
  const message = $('prompt').value.trim();
  if (!message || running || sending) return;
  const thisView = view;
  const thisSlot = slot;
  if (slot === newSlot) newSlot = {};
  opening += 1;  // The message belongs to the chat on screen, so do not switch away now.
  const mine = {};
  sending = mine;
  const settle = () => {
    if (sending === mine) sending = null;
    updateSend();
  };
  updateSend();
  showProblem('');
  $('prompt').value = '';
  let started = false;
  let step = null;
  let draw = null;
  try {
    const response = await api('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, chat_id: chatId, model: $('model').value || null, task: $('chat-task').value }),
    });
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let waiting = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      waiting += value;
      const lines = waiting.split('\n');
      waiting = lines.pop();
      for (const line of lines) {
        const part = JSON.parse(line);
        if (part.type === 'start') {
          started = true;
          // Text typed since in this new chat stays with it, now that it has an id.
          if (slot === thisSlot) slot = part.chat_id;
          else if (thisSlot !== part.chat_id && drafts.has(thisSlot)) {
            drafts.set(part.chat_id, drafts.get(thisSlot));
            drafts.delete(thisSlot);
          }
          settle();
          loadChats();
        }
        if (thisView !== view) continue;
        if (part.type === 'start') {
          if (!chatId) {
            $('messages').replaceChildren();
            $('chat-title').textContent = part.title;
          }
          chatId = part.chat_id;
          step = part.step;
          step.result = '';
          draw = addStep(step);
          setRunning(step);
        } else if (part.type === 'text') {
          step.result += part.text;
          draw(step);
        } else if (part.type === 'end') {
          step = { ...step, ...part.step };
          draw(step);
          setRunning(null);
        }
      }
    }
    if (!started) throw new Error('The app closed the connection before the reply began.');
    if (thisView === view && step && step.state === 'running') throw new Error('The connection to the app was lost. Open this chat again to see the reply.');
  } catch (error) {
    if (!started) {
      // A message that was not sent goes back in its own chat's box, above anything typed there since.
      const joined = (later) => (later ? `${message}\n\n${later}` : message);
      if (slot === thisSlot) {
        if (!chatId) slot = newSlot;
        $('prompt').value = joined($('prompt').value);
        showProblem(`${error.message} Your message was not sent and is back in the box.`);
      } else {
        // A new chat that never began has no row in the list, so its text goes to the next new chat, if that is empty.
        const text = joined(drafts.get(thisSlot));
        drafts.delete(thisSlot);
        let where = " It is back in the new chat's box.";
        if (typeof thisSlot === 'string') {
          drafts.set(thisSlot, text);
          where = " It is back in that chat's box.";
        } else if (slot === newSlot ? $('prompt').value : drafts.get(newSlot)) {
          keepApart(text);
          where = '';
        } else if (slot === newSlot) $('prompt').value = text;
        else drafts.set(newSlot, text);
        showProblem(`${error.message} A message in another chat was not sent.${where}`);
      }
    } else if (thisView === view && step && step.state === 'running') {
      // A fault after the reply ended is harmless, and must not touch a newer reply.
      setRunning(null);
      showProblem(error.message);
    }
  }
  settle();
  loadChats();
  loadStatus();
}

// Keeps a message that was not sent away from other text, until the person says where it goes.
function keepApart(text) {
  const box = element('p', 'problem', 'A message for another new chat was not sent. It is kept apart from what you typed since. ');
  const add = element('button', '', 'Add it to this box');
  const drop = element('button', '', 'Throw it away');
  add.type = drop.type = 'button';
  add.addEventListener('click', () => {
    $('prompt').value = [text, $('prompt').value].filter(Boolean).join('\n\n');
    updateSend();
    box.remove();
  });
  drop.addEventListener('click', () => box.remove());
  box.append(add, ' ', drop);
  $('problem').after(box);
}

async function stop() {
  if (!running) return;
  $('stop').disabled = true;
  try {
    await api(`/api/replies/${running.id}/stop`, { method: 'POST' });
  } catch (error) {
    $('stop').disabled = false;
    showProblem(error.message);
  }
}

// Lists

function row(name, detail, tag, good) {
  const item = element('li');
  const text = element('div');
  text.append(element('span', 'row-name', name), element('span', 'row-detail', detail));
  item.append(text, element('span', good ? 'tag good' : 'tag', tag));
  return item;
}

async function fill(listId, url, toRows) {
  try {
    $(listId).replaceChildren(...toRows(await (await api(url)).json()));
  } catch (error) {
    $(listId).replaceChildren(element('li', '', error.message));
  }
}

function markOpenChat() {
  for (const button of document.querySelectorAll('#chats .open')) {
    if (button.dataset.id === chatId) button.setAttribute('aria-current', 'true');
    else button.removeAttribute('aria-current');
  }
}

async function removeChat(chat) {
  if (!window.confirm(`Delete "${chat.title}"? This cannot be undone.`)) return;
  try {
    await api(`/api/chats/${chat.id}`, { method: 'DELETE' });
    if (chat.id === chatId) newChat();
    drafts.delete(chat.id);
  } catch (error) {
    showProblem(error.message);
  }
  loadChats();
}

async function loadChats() {
  await fill('chats', '/api/chats', (data) => {
    if (!data.chats.length) return [element('li', 'row-detail', 'No saved chats.')];
    return data.chats.map((chat) => {
      const item = element('li');
      const open = element('button', 'open', chat.title);
      const remove = element('button', 'remove', 'Delete');
      open.type = remove.type = 'button';
      open.dataset.id = chat.id;
      open.title = chat.title;
      remove.setAttribute('aria-label', `Delete ${chat.title}`);
      open.addEventListener('click', () => openChat(chat.id));
      remove.addEventListener('click', () => removeChat(chat));
      item.append(open, remove);
      return item;
    });
  });
  markOpenChat();
}

function loadStatus() {
  fill('features', '/api/status', (data) => {
    $('test-label').hidden = !data.automated;
    return data.features.map(f => row(f.name, f.detail, f.available ? 'Ready' : 'Unavailable', f.available));
  });

  fill('models', '/api/models', (data) => {
    const picked = $('model').value;
    $('model').replaceChildren(new Option('Choose for me', ''),
      ...data.models.filter((m) => m.can.includes('chat') && m.installed).map((m) => new Option(m.name, m.role)));
    if ([...$('model').options].some((o) => o.value === picked)) $('model').value = picked;
    if (data.problem) return [element('li', '', data.problem)];
    return data.models.map((m) => {
      const score = m.scores ? `${m.scores.passed} of ${m.scores.total} on our tests` : 'Not tested yet';
      return row(m.name, `${m.job}. ${score}.`, m.installed ? 'Installed' : 'Not installed', m.installed);
    });
  });
}

$('chat-task').addEventListener('change', () => {
  const summary = $('chat-task').value === 'summary';
  $('model').disabled = summary;
  if (summary) $('model').value = '';
  $('prompt').placeholder = summary ? 'Paste the text to summarise' : 'Type a question';
  $('send').textContent = summary ? 'Summarise' : 'Send';
  $('prompt').focus();
});
$('composer').addEventListener('submit', send);
$('stop').addEventListener('click', stop);
$('new-chat').addEventListener('click', newChat);
$('prompt').addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('composer').requestSubmit();
  }
});

newChat();
loadChats();
loadStatus();
