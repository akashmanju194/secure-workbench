// Shows what the server says is working. Nothing on this page is filled in by hand.

function row(name, detail, tag, good) {
  const item = document.createElement('li');
  const text = document.createElement('div');
  const title = document.createElement('span');
  const note = document.createElement('span');
  const label = document.createElement('span');
  title.className = 'row-name';
  title.textContent = name;
  note.className = 'row-detail';
  note.textContent = detail;
  label.className = good ? 'tag good' : 'tag';
  label.textContent = tag;
  text.append(title, note);
  item.append(text, label);
  return item;
}

async function fill(listId, url, toRows) {
  const list = document.getElementById(listId);
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`status ${response.status}`);
    list.replaceChildren(...toRows(await response.json()));
  } catch (error) {
    const item = document.createElement('li');
    item.textContent = `Could not load this list (${error.message}). Check that the app is still running.`;
    list.replaceChildren(item);
  }
}

fill('features', '/api/status', (data) =>
  data.features.map((f) => row(f.name, f.detail, f.available ? 'Available' : 'Not available yet', f.available)));

fill('models', '/api/models', (data) =>
  data.models.map((m) => row(m.name, m.job, m.tested ? 'Tested' : 'Not tested', m.tested)));
