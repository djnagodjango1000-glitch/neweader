import * as storage from './storage.js';

const find = (id) => document.getElementById(id);
const model = {
  library: { feeds: [], articles: [] },
  scope: 'unread',
  pane: 'list',
  selected: null,
  opml: '',
};
const dateFormat = new Intl.DateTimeFormat('ja', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, data) {
  const options = { signal: AbortSignal.timeout(12000) };
  if (data !== undefined) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(data);
  }
  const response = await fetch('/api/' + path, options);
  const payload = await response.json();
  if (!response.ok) {
    const error = new Error(payload.error || 'サーバーと通信できませんでした。');
    error.status = response.status;
    throw error;
  }
  return payload;
}

function readableError(error) {
  return error.status ? error.message : '通信または端末への保存に失敗しました。';
}

function status(text) {
  if (find('sync-status').textContent !== text) find('sync-status').textContent = text;
}

function showReader() {
  find('signin').hidden = true;
  find('app').hidden = false;
}

function showLogin(message = '') {
  find('app').hidden = true;
  find('signin').hidden = false;
  find('login-error').textContent = message;
}

function setPane(pane) {
  model.pane = pane;
  find('app').dataset.pane = pane;
  syncNav();
}

function leaveArticle(pane = 'list') {
  if (history.state?.neweaderArticle) {
    history.replaceState(null, '');
  }
  setPane(pane);
}

function syncNav() {
  for (const button of document.querySelectorAll('button[data-scope], button[data-mobile]')) {
    const active = button.dataset.mobile === 'feeds'
      ? model.pane === 'feeds'
      : button.dataset.scope === model.scope && (!button.dataset.mobile || model.pane !== 'feeds');
    button.setAttribute('aria-current', String(active));
  }
}

function selectScope(scope) {
  model.scope = scope;
  leaveArticle();
  render();
  find('articles').parentElement.scrollTop = 0;
}

function renderFeeds() {
  const groups = new Map();
  for (const feed of model.library.feeds) {
    for (const folder of feed.folders.length ? feed.folders : ['']) {
      if (!groups.has(folder)) groups.set(folder, []);
      groups.get(folder).push(feed);
    }
  }
  const content = document.createDocumentFragment();
  for (const [folder, feeds] of groups) {
    if (folder) content.append(element('h3', folder, 'folder'));
    for (const feed of feeds) {
      const button = element('button', feed.title, 'feed');
      button.type = 'button';
      button.dataset.scope = 'feed:' + feed.id;
      content.append(button);
      if (feed.error) content.append(element('p', feed.error, 'feed-error'));
    }
  }
  find('feeds').replaceChildren(content);
}

function articleFeed(article) {
  return model.library.feeds.find((feed) => feed.id === article.feed)?.title || '購読';
}

function articleDate(article) {
  const date = new Date(article.published);
  return Number.isNaN(date.getTime()) ? '' : dateFormat.format(date);
}

function renderList() {
  const feed = model.library.feeds.find((item) => 'feed:' + item.id === model.scope);
  const title = feed?.title || ({ unread: '未読', all: 'すべて', saved: '保存済み' })[model.scope] || '購読';
  const articles = model.library.articles.filter((article) => {
    if (feed) return article.feed === feed.id;
    if (model.scope === 'unread') return !article.read;
    if (model.scope === 'saved') return article.saved;
    return true;
  });
  find('scope-title').textContent = title;
  find('scope-count').textContent = articles.length + ' 件';
  const content = document.createDocumentFragment();
  for (const article of articles) {
    const group = element('li');
    const button = element('button', '', 'row');
    button.type = 'button';
    button.dataset.article = article.id;
    button.classList.toggle('unread', !article.read);
    button.classList.toggle('is-open', article.id === model.selected?.id);
    if (article.id === model.selected?.id) button.setAttribute('aria-current', 'true');
    const meta = element('span', '', 'row-meta');
    meta.append(element('span', articleFeed(article)), element('span', articleDate(article)));
    if (!article.read) meta.append(element('span', '未読', 'unread-label'));
    if (article.saved) meta.append(element('span', '保存済み'));
    button.append(meta, element('span', article.title, 'row-title'));
    group.append(button);
    content.append(group);
  }
  find('articles').replaceChildren(content);
  find('empty').hidden = articles.length > 0;
  const first = model.library.feeds.length === 0;
  const labels = {
    unread: ['未読の記事はありません', '新着が届くとここに表示されます。'],
    saved: ['保存済みの記事はありません', '記事を開いて「保存」を選ぶと、ここで読み返せます。'],
    all: ['記事はまだありません', '購読先を更新すると、新着を確認できます。'],
  };
  const empty = first
    ? ['購読先を追加しましょう', 'RSS・Atom の URL を入力するか、移行と設定から OPML を取り込めます。']
    : (labels[model.scope] || labels.all);
  find('empty-title').textContent = empty[0];
  find('empty-description').textContent = empty[1];
  find('empty-add').hidden = !first;
}

function renderArticle() {
  const article = model.library.articles.find((item) => item.id === model.selected?.id) || model.selected;
  model.selected = article;
  if (!article) return;
  find('reader-empty').hidden = true;
  find('article').hidden = false;
  find('article-title').textContent = article.title;
  find('article-meta').textContent = [articleFeed(article), articleDate(article)].filter(Boolean).join(' ・ ');
  find('article-body').textContent = article.body || '配信元のページで記事を読めます。';
  const link = find('article-link');
  link.hidden = !/^https?:\/\//.test(article.url);
  if (!link.hidden) link.href = article.url;
  else link.removeAttribute('href');
  find('toggle-read').textContent = article.read ? '未読に戻す' : '既読にする';
  find('toggle-saved').textContent = article.saved ? '保存済み' : '保存';
  find('toggle-saved').setAttribute('aria-pressed', String(Boolean(article.saved)));
}

function render() {
  const previous = document.activeElement?.dataset;
  renderFeeds();
  renderList();
  renderArticle();
  syncNav();
  if (previous?.article || previous?.scope) {
    const buttons = document.querySelectorAll(previous.article ? '#articles button' : '#feeds button');
    for (const button of buttons) {
      if (previous.article === button.dataset.article && previous.scope === button.dataset.scope) {
        button.focus({ preventScroll: true });
        break;
      }
    }
  }
}

function apply(library, ops) {
  const byId = new Map(library.articles.map((article) => [article.id, article]));
  for (const op of ops) {
    const article = byId.get(op.article);
    if (article) article[op.field] = op.value;
  }
  if (JSON.stringify(library) !== JSON.stringify(model.library)) {
    model.library = library;
    render();
  }
}

async function cached() {
  const snapshot = await storage.load();
  if (snapshot.library) {
    apply(snapshot.library, snapshot.ops);
    showReader();
  }
  return snapshot;
}

let syncing = false;
let syncAgain = false;
let endingSession = false;

function locked(work) {
  if (navigator.locks) return navigator.locks.request('neweader-sync', work);
  return work();
}

async function sync() {
  if (endingSession) return;
  if (syncing) {
    syncAgain = true;
    return;
  }
  syncing = true;
  try {
    await locked(async () => {
      if (endingSession) return;
      const { keys, ops } = await storage.load();
      if (navigator.onLine === false) {
        await cached();
        status(ops.length ? `オフライン · 未送信 ${ops.length} 件` : 'オフライン');
        return;
      }
      const library = ops.length ? await api('sync', { ops: ops.slice(0, 100) }) : await api('state');
      await storage.accept(library, keys.slice(0, 100));
      const remaining = await cached();
      status(remaining.ops.length ? `未送信 ${remaining.ops.length} 件` : '同期済み');
      if (remaining.ops.length) syncAgain = true;
    });
  } catch (error) {
    if (error.status === 401) {
      const snapshot = await storage.load();
      showLogin(snapshot.ops.length ? 'ログインすると、未送信の操作を同期します。' : '');
    } else {
      status('同期できません');
      if (find('app').hidden) showLogin(readableError(error));
    }
  } finally {
    syncing = false;
    if (syncAgain && !endingSession) {
      syncAgain = false;
      void sync();
    }
  }
}

async function mutate(field, value) {
  if (endingSession || !model.selected) return;
  const article = model.selected.id;
  try {
    await storage.enqueue({ id: crypto.randomUUID(), article, field, value });
    await cached();
    void sync();
  } catch (error) {
    status(readableError(error));
  }
}

async function openArticle(id) {
  const article = model.library.articles.find((entry) => entry.id === id);
  if (!article) return;
  if (matchMedia('(max-width: 870px)').matches && !history.state?.neweaderArticle) {
    history.pushState({ neweaderArticle: true }, '');
  }
  model.selected = article;
  setPane('reader');
  render();
  find('reader').scrollTop = 0;
  find('reader').focus({ preventScroll: true });
  if (!article.read) await mutate('read', true);
}

function subscribeDialog() {
  find('subscribe-error').textContent = '';
  find('subscribe-dialog').showModal();
}

document.querySelectorAll('[data-close]').forEach((button) => {
  button.addEventListener('click', () => button.closest('dialog').close());
});

find('app').addEventListener('click', (event) => {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.dataset.article) void openArticle(button.dataset.article);
  else if (button.dataset.scope) selectScope(button.dataset.scope);
  else if (button.dataset.mobile === 'feeds') leaveArticle('feeds');
});
function returnToList() {
  setPane('list');
  const selected = model.selected?.id;
  const button = Array.from(document.querySelectorAll('#articles button')).find((row) => row.dataset.article === selected);
  button?.focus({ preventScroll: true });
}

find('back').addEventListener('click', () => {
  if (history.state?.neweaderArticle) history.back();
  else returnToList();
});
window.addEventListener('popstate', () => {
  if (!history.state?.neweaderArticle && model.pane === 'reader') returnToList();
});

find('toggle-read').addEventListener('click', () => void mutate('read', !model.selected.read));
find('toggle-saved').addEventListener('click', () => void mutate('saved', !model.selected.saved));
find('subscribe').addEventListener('click', subscribeDialog);
find('empty-add').addEventListener('click', subscribeDialog);
find('settings').addEventListener('click', () => find('settings-dialog').showModal());

find('refresh').addEventListener('click', async () => {
  status('新着を確認中');
  try {
    await api('refresh', {});
    await sync();
  } catch (error) {
    status(readableError(error));
  }
});

find('login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    await api('login', { password: find('password').value });
    find('password').value = '';
    await sync();
  } catch (error) {
    find('login-error').textContent = readableError(error);
  }
});

find('subscribe-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const submit = event.submitter;
  submit.disabled = true;
  try {
    await api('subscribe', { url: find('feed-url').value, folder: find('feed-folder').value });
    event.target.reset();
    find('subscribe-dialog').close();
    selectScope('all');
    await sync();
  } catch (error) {
    find('subscribe-error').textContent = readableError(error);
  } finally {
    submit.disabled = false;
  }
});

find('opml-file').addEventListener('change', async (event) => {
  const file = event.target.files[0];
  const message = find('opml-status');
  find('import').hidden = true;
  model.opml = '';
  if (!file) return;
  if (file.size > 1024 * 1024) {
    message.textContent = '1 MB 以下のファイルを選んでください。';
    return;
  }
  try {
    const opml = await file.text();
    const count = await api('import/preview', { opml });
    if (file !== event.target.files[0]) return;
    message.textContent = `新規 ${count.new} 件・登録済み ${count.existing} 件・フォルダ ${count.folders} 件・対象外 ${count.skipped} 件`;
    model.opml = opml;
    find('import').hidden = count.new + count.existing === 0;
  } catch (error) {
    if (file === event.target.files[0]) message.textContent = readableError(error);
  }
});

find('import').addEventListener('click', async () => {
  const button = find('import');
  button.disabled = true;
  try {
    const result = await api('import', { opml: model.opml });
    find('opml-status').textContent = `${result.added} 件の購読先を追加しました。`;
    find('opml-file').value = '';
    button.hidden = true;
    await sync();
  } catch (error) {
    find('opml-status').textContent = readableError(error);
  } finally {
    button.disabled = false;
  }
});

find('logout').addEventListener('click', async () => {
  await sync();
  endingSession = true;
  try {
    await locked(async () => {
      if ((await storage.load()).ops.length) {
        find('opml-status').textContent = '未送信の操作があります。同期してからログアウトしてください。';
        return;
      }
      await api('logout', {});
      await storage.clear();
      location.reload();
    });
  } catch (error) {
    find('opml-status').textContent = readableError(error);
  } finally {
    endingSession = false;
  }
});

window.addEventListener('online', () => void sync());
window.addEventListener('offline', () => void sync());
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) void sync();
});
setInterval(() => {
  if (!document.hidden && !find('app').hidden) void sync();
}, 15000);

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}
render();
try {
  const snapshot = await cached();
  if (!snapshot.library && !navigator.onLine) showLogin('最初のログインには通信が必要です。');
  await sync();
} catch (error) {
  showLogin(readableError(error));
}
