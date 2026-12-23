// SPDX-License-Identifier: MIT
// Copyright (C) 2026 Avnet
// Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

// The switch that allows driving Duck over Bluetooth from a nearby browser, its pairing window, and
// Forget paired devices. The Bluetooth service itself runs in the host hardware service (ble_control.py).
(() => {
  const {t, setText} = window.DuckPanelLanguage;
  const toggle = document.getElementById('bt-enabled');
  const pair = document.getElementById('bt-pair');
  const forget = document.getElementById('bt-forget');
  const stateLabel = document.getElementById('bt-state');
  let busy = false;
  let last = {};

  function detail(status) {
    if (status.error) {
      const text = status.error;
      return () => text;
    }
    if (!status.enabled) {
      return () => t('Off. Turn it on to drive Duck from Chrome or Edge on an Android phone or a computer nearby, '
                     + 'on the XGO-Duck /IOTCONNECT Solution\'s Bluetooth page.',
                     '已关闭。开启后，可在附近的安卓手机或电脑上用 Chrome / Edge 打开 XGO-Duck /IOTCONNECT Solution 的蓝牙页面控制小鸭。');
    }
    const parts = [];
    if (status.pairing_s > 0) {
      parts.push(t(`Pairing open for ${status.pairing_s} s: connect from the new phone or PC now.`,
                   `配对窗口剩余 ${status.pairing_s} 秒：请立即在新手机或电脑上连接。`));
    } else {
      parts.push(t('Only paired devices can connect. Press Pair a phone or PC to add another.',
                   '仅已配对设备可连接。按“配对手机或电脑”添加新设备。'));
    }
    parts.push(t(`${status.paired || 0} paired`, `已配对 ${status.paired || 0} 台`));
    if (status.name) parts.push(t('appears as ', '设备名 ') + status.name);
    const text = parts.join(' · ');
    return () => text;
  }

  function render(status) {
    last = status;
    const on = status.enabled === true;
    const [en, zh] = status.error ? ['unavailable', '不可用'] : !on ? ['off', '关闭']
      : status.pairing_s > 0 ? ['pairing', '配对中'] : status.advertising ? ['ready', '就绪'] : ['starting', '启动中'];
    setText('bt-state', () => t(en, zh));
    stateLabel.classList.toggle('offline', !on || !!status.error || !status.advertising);
    toggle.checked = on;
    toggle.disabled = busy;
    pair.disabled = busy || !on;
    forget.disabled = busy || !status.paired;
    setText('bt-enabled-state', () => on ? t('On', '开') : t('Off', '关'));
    setText('bt-detail', detail(status));
  }

  async function refresh() {
    try {
      const response = await fetch('/api/bluetooth/status', {cache: 'no-store'});
      if (response.ok) render(await response.json());
    } catch (error) {
      render({error: t('Duck is not answering.', '小鸭无响应。')});
    }
  }

  async function post(body) {
    busy = true;
    render(last);
    try {
      const response = await fetch('/api/bluetooth/control', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Duck-Bluetooth': '1'},
        body: JSON.stringify(body),
      });
      if (response.ok) render(await response.json());
    } finally {
      busy = false;
      refresh();
    }
  }

  toggle.addEventListener('change', () => post({enabled: toggle.checked}));
  pair.addEventListener('click', () => post({pair: true}));
  forget.addEventListener('click', () => {
    if (confirm(t('Forget every phone and PC paired for Bluetooth control? They will need to pair again.',
                  '清除所有已配对的手机和电脑？它们需要重新配对。'))) post({forget: true});
  });

  refresh();
  setInterval(refresh, 2000);
})();
