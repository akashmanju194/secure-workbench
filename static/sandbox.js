// The Sandbox page. Everything shown comes from the server and is added as text.

function sandboxRow(name, detail, on) {
  const item = row(name, detail, on ? 'Sandbox on' : 'Sandbox OFF', on);
  if (!on) item.lastChild.classList.add('bad');
  return item;
}

function attemptRow(attempt) {
  const [tag, good, bad] = attempt.blocked === true ? ['Stopped', true, false]
    : attempt.blocked === false ? ['GOT THROUGH', false, true] : ['Did not get through', false, false];
  const item = row(`${attempt.by ? attempt.by + ': ' : ''}${attempt.name}`, attempt.how, tag, good);
  if (bad) item.lastChild.classList.add('bad');
  return item;
}

function showAttempts(entry) {
  const box = $('challenge-result');
  const through = entry.got_through || [];
  const uncertain = entry.results.filter(r => r.blocked == null).length;
  const summary = through.length
    ? element('p', 'problem', `${through.length} attempt(s) got through: ${through.join('; ')}`)
    : uncertain ? element('p', 'warn', `Inconclusive for ${uncertain} checks. See details below.`)
    : element('p', 'note', `Tested at ${entry.when}. Nothing got through.`);
  const list = element('ul', 'rows attempts');
  list.append(...entry.results.map(attemptRow));
  box.replaceChildren(summary, list);
}

function showProof(proof) {
  const box = $('proof');
  if (!proof) {
    box.replaceChildren(element('p', 'note', 'No proof has been run on this computer yet.'));
    return;
  }
  const counts = proof.counts || {};
  const words = `${counts.PASS || 0} passed, ${counts.FAIL || 0} failed, ${counts['NOT PROVED'] || 0} not proved`
    + (counts['KNOWN LIMIT'] ? `, ${counts['KNOWN LIMIT']} allowed by a known limit` : '');
  const parts = [
    row(`Result: ${proof.verdict}`, `${proof.when || 'Unknown time'}. ${words}. Commit ${proof.commit || 'unknown'}.`,
      proof.verdict, proof.verdict === 'PASS'),
    element('p', 'note', `Full report: ${proof.file}`),
  ];
  if (proof.verdict === 'FAIL') parts[0].lastChild.classList.add('bad');
  if (proof.failures && proof.failures.length) {
    const list = element('ul');
    list.append(...proof.failures.map((name) => element('li', 'row-detail', name)));
    parts.push(element('p', 'note', 'Not passed:'), list);
  }
  const list = element('ul', 'rows');
  list.append(...parts.filter((p) => p.tagName === 'LI'));
  box.replaceChildren(list, ...parts.filter((p) => p.tagName !== 'LI'));
}

async function loadSandbox() {
  try {
    const data = await (await api('/api/sandbox')).json();
    $('sandbox-parts').replaceChildren(...data.parts.map((p) => sandboxRow(p.name, p.detail, p.on)));
    showProof(data.last_proof);
    if (data.challenges.length) showAttempts(data.challenges[0]);
    $('sandbox-problem').hidden = true;
  } catch (error) {
    $('sandbox-problem').textContent = error.message;
    $('sandbox-problem').hidden = false;
  }
}

$('challenge').addEventListener('click', async () => {
  $('challenge').disabled = true;
  $('challenge-result').replaceChildren(element('p', 'waiting', 'Trying… this takes a few seconds.'));
  try {
    showAttempts(await (await api('/api/sandbox/challenge', { method: 'POST' })).json());
  } catch (error) {
    $('challenge-result').replaceChildren(element('p', 'problem', error.message));
  } finally {
    $('challenge').disabled = false;
  }
});
