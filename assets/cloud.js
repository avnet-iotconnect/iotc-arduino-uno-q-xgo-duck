// SPDX-License-Identifier: MIT
// Copyright (C) 2026 Avnet
// Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

// /IOTCONNECT status and the local switch that allows or blocks cloud motion commands.
(() => {
  const {t, setText} = window.DuckPanelLanguage;
  const toggle = document.getElementById('cloud-motion');
  const stateLabel = document.getElementById('cloud-state');
  const STATES = {
    connected: ['connected', '已连接'],
    connecting: ['connecting', '连接中'],
    disconnected: ['disconnected', '已断开'],
    unprovisioned: ['not set up', '未配置'],
    error: ['connection error', '连接错误'],
    starting: ['starting', '启动中'],
    unavailable: ['unavailable', '不可用'],
  };
  let busy = false;

  function detail(status) {
    if (status.state === 'unprovisioned') {
      return () => t('No device certificate yet. See docs/iotconnect.md to set up /IOTCONNECT.',
                     '尚未安装设备证书。请按 docs/iotconnect.md 配置 /IOTCONNECT。');
    }
    const parts = [];
    if (status.duid) parts.push(t('Device ', '设备 ') + status.duid);
    if (status.last_command) parts.push(t('last command: ', '最近命令：') + status.last_command);
    if (status.last_error) parts.push(status.last_error);
    const text = parts.join(' · ');
    return () => text || t('Stop and torque-off from the cloud always work.', '云端停止和卸力命令始终有效。');
  }

  function render(status) {
    const [en, zh] = STATES[status.state] || STATES.unavailable;
    setText('cloud-state', () => t(en, zh));
    stateLabel.classList.toggle('offline', status.state !== 'connected');
    toggle.checked = status.motion_enabled === true;
    toggle.disabled = busy;
    setText('cloud-motion-state', () => toggle.checked ? t('On', '开') : t('Off', '关'));
    setText('cloud-detail', detail(status));
  }

  async function refresh() {
    try {
      const response = await fetch('/api/cloud/status', {cache: 'no-store'});
      if (response.ok) render(await response.json());
    } catch (error) {
      render({state: 'unavailable'});
    }
  }

  toggle.addEventListener('change', async () => {
    busy = true;
    toggle.disabled = true;
    try {
      const response = await fetch('/api/cloud/motion', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Duck-Cloud': '1'},
        body: JSON.stringify({enabled: toggle.checked}),
      });
      if (response.ok) render(await response.json());
    } finally {
      busy = false;
      refresh();
    }
  });

  refresh();
  setInterval(refresh, 3000);
})();
