// Representative frames from the NANO HR Follow run documented in NANO.md.
// Frame number, milliseconds since CONNECT_IND, logical channel, PHY, annotation.
const frames = [
  [180, 0, 38, 1, 'CONNECT_IND · 建连请求'],
  [181, 30.532, 19, 1, 'LL_FEATURE_REQ'],
  [189, 60.532, 27, 1, 'LL 数据帧'],
  [191, 90.530, 7, 1, 'LL_PHY_UPDATE_IND'],
  [193, 120.534, 20, 1, 'LL 数据帧'],
  [195, 150.536, 29, 1, 'ATT · 按类型读取请求'],
  [197, 180.765, 16, 1, 'ATT · 按类型读取响应'],
  [198, 210.537, 27, 1, 'ATT · 按类型读取请求'],
  [199, 240.538, 12, 1, 'LL 数据帧'],
  [200, 270.538, 8, 2, 'ATT · 读取请求'],
  [202, 300.734, 35, 2, 'LL_LENGTH_REQ'],
  [204, 330.738, 22, 2, 'LL_LENGTH_REQ'],
  [205, 360.543, 24, 2, 'LL_LENGTH_RSP'],
  [208, 390.741, 33, 2, 'ATT · 读取响应'],
  [209, 420.548, 14, 2, 'LL 数据帧'],
  [213, 451.170, 6, 2, 'ATT · 句柄值通知']
];
const chart = document.querySelector('#chart');
const detail = document.querySelector('#detail');
const play = document.querySelector('#play');
let timer;
let active;
function select(index) {
  active = index;
  nodes.forEach((node, i) => node.setAttribute('aria-pressed', i === index));
  const [number, time, channel, phy, description] = frames[index];
  const fields = ['#' + number, '+' + time.toFixed(3) + ' ms', 'CH ' + channel,
    'LE ' + phy + 'M', index ? '事件 ' + (index - 1) : '广播信道', description];
  detail.replaceChildren(...fields.map((value, i) => {
    const el = document.createElement(i ? 'span' : 'strong');
    el.textContent = value;
    return el;
  }));
}
function stop() {
  clearInterval(timer);
  timer = null;
  play.textContent = '▶ 逐帧回放';
}
const nodes = frames.map(([number, , channel, , description], i) => {
  const node = document.createElement('button');
  node.type = 'button';
  node.title = '#' + number + ' · CH' + channel + ' · ' + description;
  node.setAttribute('aria-label', node.title);
  node.style.left = i * 100 / (frames.length - 1) + '%';
  node.style.top = (39 - channel) * 100 / 39 + '%';
  if (frames[i][3] === 2) node.className = 'fast';
  node.onclick = () => { stop(); select(i); };
  node.onkeydown = e => {
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    e.preventDefault();
    const next = nodes[(i + (e.key === 'ArrowRight' ? 1 : -1) + nodes.length) % nodes.length];
    next.focus();
    next.click();
  };
  chart.append(node);
  return node;
});
document.querySelector('#line').setAttribute('points',
  frames.map((frame, i) => [i * 100, (39 - frame[2]) * 10].join(',')).join(' '));
play.onclick = () => {
  if (timer) return stop();
  select(0);
  play.textContent = '■ 停止回放';
  timer = setInterval(() => {
    select(active + 1);
    if (active === frames.length - 1) stop();
  }, 850);
};
select(0);
document.querySelector('#viewer').hidden = false;
const copy = document.querySelector('#copy');
copy.hidden = false;
copy.onclick = async () => {
  const code = document.querySelector('code');
  try {
    await navigator.clipboard.writeText(code.textContent);
    copy.textContent = '已复制';
  } catch {
    getSelection().selectAllChildren(code);
    copy.textContent = '已选中，请手动复制';
  }
  setTimeout(() => { copy.textContent = '复制'; }, 2200);
};
