// The model's expression and test output are untrusted text. Only the server can execute code.
const showCodeTasks = (() => {
  let catalog, current, generation = 0, latestCatalog = 0;
  const page = $('code-page');
  const nav = element('nav', 'card chats');
  const list = element('ul', 'rows');
  const section = element('section', 'card job');
  const body = element('div');
  const problem = element('p', 'problem');
  problem.setAttribute('role', 'alert');
  problem.hidden = true;
  nav.append(element('h2', '', 'Saved programs'), button('New program', compose), list);
  section.append(problem, body);
  page.append(nav, section);

  function issue(message) {
    problem.textContent = message || '';
    problem.hidden = !message;
  }

  function mark() {
    for (const item of list.querySelectorAll('.open')) {
      if (item.dataset.id === current) item.setAttribute('aria-current', 'true');
      else item.removeAttribute('aria-current');
    }
  }

  async function refresh() {
    const revision = ++latestCatalog;
    try {
      const data = await (await api('/api/code')).json();
      if (revision !== latestCatalog) return;
      catalog = data;
      list.replaceChildren();
      if (!data.jobs.length) list.append(element('li', 'row-detail', 'No programs yet.'));
      for (const item of data.jobs) {
        const row = element('li');
        const open = button('', () => load(item.id), 'open');
        open.dataset.id = item.id;
        open.append(element('span', 'row-name', item.title),
          element('span', 'row-detail', new Date(item.created).toLocaleString()));
        const remove = button('Delete', async () => {
          if (!window.confirm('Delete this program and its local test results?')) return;
          try {
            await api('/api/code/' + item.id, {method: 'DELETE'});
            if (current === item.id) compose();
            refresh();
          } catch (error) { issue(error.message); }
        }, 'remove');
        remove.setAttribute('aria-label', 'Delete ' + item.title);
        row.append(open, remove);
        list.append(row);
      }
      mark();
      if (!body.childElementCount) compose();
    } catch (error) { issue(error.message); }
  }

  async function action(trigger, path, data) {
    const ticket = generation;
    trigger.disabled = true;
    issue();
    try {
      const answer = await (await api(path, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
      })).json();
      if (ticket === generation) load(answer.id || current);
      refresh();
    } catch (error) {
      if (ticket === generation) issue(error.message);
    } finally { trigger.disabled = false; }
  }

  function compose() {
    if (!catalog) return;
    current = null;
    generation++;
    mark();
    issue();
    const task = element('select');
    task.id = 'code-task';
    for (const option of catalog.tasks) task.add(new Option(option.name, option.id));
    const taskLabel = element('label', 'reason', 'Calculation');
    taskLabel.append(task);
    const brief = element('p', 'asked');
    function update() {
      const choice = catalog.tasks[task.selectedIndex];
      brief.textContent = choice.brief + ' Result in ' + choice.unit + '.';
    }
    task.addEventListener('change', update);
    update();
    const input = element('textarea');
    input.rows = 2;
    input.maxLength = 2200;
    input.id = 'code-values';
    input.placeholder = 'Enter two to 100 numbers, separated by commas or spaces.';
    const inputLabel = element('label', 'reason', 'Thickness readings in mm, oldest first and equally spaced');
    inputLabel.append(input);
    const example = button('Use invented readings', () => {
      input.value = '12, 11.8, 11.5, 11.4';
      input.focus();
    });
    const submit = button('Generate and test', (trigger) => {
      const parts = input.value.trim().split(/\s*,\s*|\s+/);
      if (parts.length < 2 || parts.length > 100 || parts.some(x => !/^(?:\d+\.?\d*|\.\d+)$/.test(x))) {
        issue('Enter 2 to 100 positive numbers. Use a decimal point and separate readings with commas or spaces.');
        input.focus();
        return;
      }
      action(trigger, '/api/code', {task: task.value, values: parts.map(Number)});
    }, 'primary');
    body.replaceChildren(element('h2', '', 'Code and test'),
      element('p', 'note', 'A local model writes the calculation inside a Python function. The workbench checks its syntax and runs it in the sandbox. Your readings stay out of the model prompt.'),
      taskLabel, brief, inputLabel, submit, example,
      element('p', 'row-detail', 'Up to three attempts on invented practice data. Three separate tests and your readings are checked once, without giving the model those answers.'),
      element('p', 'warn', catalog.method));
    if (catalog.automated) body.prepend(element('p', 'warn', AUTOMATED));
  }

  async function load(id) {
    const ticket = ++generation;
    current = id;
    mark();
    issue();
    try {
      const program = await (await api('/api/code/' + id)).json();
      if (ticket !== generation) return;
      render(program);
      if (program.state === 'running') {
        setTimeout(() => {
          if (ticket === generation && !page.hidden) load(id);
        }, 1200);
      }
    } catch (error) {
      if (ticket === generation) issue(error.message);
    }
  }

  function format(value) {
    return Number(value.toPrecision(10)).toString();
  }

  function results(attempt, unit) {
    const box = element('div', 'table-box');
    const table = element('table', 'results');
    const header = table.createTHead().insertRow();
    for (const title of ['Test', 'Input (mm)', 'Expected (' + unit + ')', 'Returned', 'Check']) {
      header.append(element('th', '', title));
    }
    const rows = table.createTBody();
    function add(label, check) {
      const row = rows.insertRow();
      for (const value of [label, check.values.join(', '), format(check.expected), format(check.actual)]) {
        row.insertCell().textContent = value;
      }
      row.insertCell().append(element('span', check.passed ? 'tag good' : 'tag bad', check.passed ? 'Pass' : 'Fail'));
    }
    for (const check of attempt.practice) add('Practice', check);
    for (const check of attempt.held_out || []) add('Held out', check);
    if (attempt.requested) add('Your series', attempt.requested);
    box.append(table);
    return box;
  }

  function render(program) {
    const step = program.steps[0];
    const attempts = step.details.attempts || [];
    const final = attempts.at(-1);
    const path = '/api/code/' + program.id;
    const automated = program.automated || program.steps.at(-1).details.automated;
    body.replaceChildren(element('h2', '', program.title), element('p', 'note', program.brief),
      element('p', 'asked', program.values.join(', ') + ' mm'),
      element('p', 'note', step.model_name + ' • ' + step.model_reason));
    if (automated) body.prepend(element('p', 'warn', AUTOMATED));
    if (program.state === 'running') {
      body.append(element('p', 'waiting', 'Generating and testing locally. The model may need time to load.'),
        button('Stop', (trigger) => action(trigger, path + '/stop', {})));
      return;
    }
    if (step.error) body.append(element('p', 'problem', step.error));
    if (['review', 'approved'].includes(program.state)) {
      body.append(element('p', 'checked-answer', format(final.requested.actual) + ' ' + program.unit +
        ' • 7 checks passed with the sandboxed runner'));
    }
    body.append(element('p', 'warn', catalog.method));
    attempts.forEach((attempt, index) => {
      body.append(element('h3', '', 'Attempt ' + (index + 1)), element('pre', '', attempt.code || attempt.reply || 'Empty model reply.'));
      if (attempt.error) body.append(element('p', 'warn', attempt.error));
      if (attempt.practice) body.append(results(attempt, program.unit));
    });
    if (program.state === 'review') {
      body.append(element('p', 'note', 'Review the function before approving. The downloaded script accepts readings as command-line arguments. Its file contains no personal readings.'),
        button(automated || catalog.automated ? 'Approve for a test' : 'Approve program',
          trigger => action(trigger, path + '/approve', {version: program.version}), 'primary'));
    }
    if (program.state === 'approved') {
      const link = element('a', 'row-name', 'Download ' + program.task + '.py');
      link.href = path + '/file';
      link.download = program.task + '.py';
      body.append(link, element('pre', '', program.steps.at(-1).result));
    }
    const detail = element('details', 'steps');
    detail.append(element('summary', '', 'Model and test details'), element('p', 'passage-text',
      step.model_id + ' • ' + step.model_digest + '\nOllama ' + step.runtime_version +
      '\nPractice and held-out inputs are invented. The checker uses relative tolerance 1e-9 and absolute tolerance 1e-10. Results are displayed to 10 significant digits.' +
      (program.state === 'approved' ? '\nFile SHA-256 ' + program.steps.at(-1).details.sha256 : '')));
    body.append(detail);
  }

  return () => {
    refresh();
    if (current) load(current);
  };
})();
