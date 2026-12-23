const $=id=>document.getElementById(id);
const {t,setText}=window.DuckPanelLanguage;
const serverMessages=new Map([
  ['Request failed.','请求失败。'],
  ['Could not read robot status.','暂时无法读取小鸭状态。'],
  ['Not calibrated. Hold the board upright and still.','尚未标定，请将主板竖直放稳。'],
  ['Saved IMU calibration loaded.','已加载保存的 IMU 标定。'],
  ['IMU calibrated and saved.','IMU 标定已保存。'],
  ['IMU calibration reset. Previous calibration backed up.','IMU 标定已重置，原标定结果已备份。'],
  ['Calibration cancelled. Previous calibration kept.','标定已取消，已保留上一次结果。'],
  ['Calibration could not be loaded. Calibrate again or reset it.','无法加载 IMU 标定，请重新标定或重置。'],
  ['IMU calibration is in progress. Wait for it to finish or exit calibration.','IMU 正在标定，请等待完成或退出标定。'],
  ['Hold the board upright with the battery connector pointing up.','请让主板保持竖直，电池接口朝上。'],
  ['Stop motion and hold the board upright and still.','请停止运动，将主板竖直放稳。'],
  ['Unload all joints before calibrating the IMU.','请先卸力所有舵机，再标定 IMU。'],
  ['Wait for the current action to finish before calibrating.','请等当前动作完成后再标定。'],
  ['IMU readings are stale. Check the connection and try again.','IMU 读数已过期，请检查连接后重试。'],
  ['IMU readings were interrupted. Try again.','IMU 读数中断，请重试。'],
  ['The IMU restarted. Try again.','IMU 已重启，请重试。'],
  ['Not enough IMU readings. Check the connection and try again.','IMU 读数不足，请检查连接后重试。'],
  ['Not enough IMU readings. Keep the board still and try again.','IMU 读数不足，请保持主板静止后重试。'],
  ['Unexpected acceleration. Keep the board still and try again.','加速度异常，请保持主板静止后重试。'],
  ['Movement detected. Hold the board still and try again.','检测到晃动，请保持主板静止后重试。'],
  ['Gyroscope zero offset is too large. Check the IMU and try again.','陀螺仪零偏过大，请检查 IMU 后重试。'],
  ['Calibration cancelled because the control mode changed.','控制模式已切换，标定已取消。'],
  ['Calibration cancelled because the app stopped.','应用已停止，标定已取消。'],
  ['App stopped. Calibration cancelled.','应用已停止，标定已取消。'],
  ['Stop motion before resetting IMU calibration.','请先停止运动，再重置 IMU 标定。'],
  ['Could not reset calibration. Previous calibration kept.','无法重置 IMU 标定，已保留上一次结果。'],
  ['MCU feedback is stale','STM32 反馈已过期。'],
  ['IMU feedback is stale','IMU 反馈已过期。'],
  ['required servo feedback / IMU missing','缺少必要的舵机或 IMU 反馈。'],
  ['STM32 feedback timed out; motion paused, holding last targets','STM32 反馈超时，运动已暂停，舵机保持上一次目标位置。'],
  ['sensor feedback lost; disarmed','传感器反馈中断，舵机已卸力。'],
  ['MCU released torque during the feedback pause','反馈中断期间，STM32 已卸力。'],
  ['calibrate/servo_debug heartbeat lost; exited','标定或舵机设置页面失去连接，已退出当前模式。'],
  ['exit calibrate/servo_debug first','请先退出标定或舵机设置。'],
  ['exit calibrate/servo_debug before sit/stand','请先退出标定或舵机设置，再执行坐下或站起。'],
  ['motion commands disabled in calibrate/servo_debug','标定或舵机设置期间无法发送运动指令。'],
  ['Action preparation timed out; action cancelled.','动作准备超时，已取消。'],
  ['Roulade start timed out; action cancelled.','翻滚启动超时，已取消。'],
  ['stand up before switching to walk','请先站起，再切换到行走。'],
  ['stand up before switching roller mode','请先站起，再切换滑行模式。'],
  ['stand up before starting pick','请先站起，再叼东西。'],
  ['stand up before starting roulade','请先站起，再翻滚。'],
  ['wait for the current action to finish preparing','请等待当前动作准备完成。'],
  ['wait for kick to finish before switching to walk','请等踢球完成后再切换到行走。'],
  ['wait for kick to finish before switching roller mode','请等踢球完成后再切换滑行模式。'],
  ['wait for roulade to finish before switching roller mode','请等翻滚完成后再切换滑行模式。'],
  ['wait for kick to finish before sit/stand','请等踢球完成后再坐下或站起。'],
  ['wait for kick to finish before pick','请等踢球完成后再叼东西。'],
  ['wait for kick to finish before roulade','请等踢球完成后再翻滚。'],
  ['wait for pick/roulade to finish before sitting','请等叼取或翻滚完成后再坐下。'],
  ['wait for get-up recovery before sit/stand','请等待起身完成，再坐下或站起。'],
  ['sit/stand is already active','坐下或站起动作正在进行。'],
  ['stand is only available after sit','小鸭坐下后才能执行站起动作。'],
  ['kick requires shadow/policy mode','请先切换到仅推理或行走模式，再踢球。'],
  ['pick requires shadow/policy mode','请先切换到仅推理或行走模式，再叼东西。'],
  ['roulade requires shadow/policy mode','请先切换到仅推理或行走模式，再翻滚。'],
  ['kick only while walking upright with no other action','踢球需要小鸭在行走模式下站稳，且没有其他动作。'],
  ['pick only while walking upright','叼东西需要小鸭在行走模式下站稳。'],
  ['roulade only while walking','翻滚需要小鸭处于行走模式。'],
  ['wait for roulade to finish','请等待翻滚结束。'],
  ['wait for IMU feedback before roulade','请等待 IMU 反馈后再翻滚。'],
  ['command exceeds bounds','指令参数超出范围。'],
  ['walking vx must be between -0.2 and 0.2','行走前后速度 vx 必须在 −0.2 到 0.2 之间。'],
  ['action scale must be within [0,2]','动作幅度必须在 0 到 2 之间。'],
  ['gyro alpha must be between 0 and 0.95','陀螺仪平滑参数必须在 0 到 0.95 之间。'],
  ['gravity tau must be between 0.01 and 2 seconds','重力平滑时间必须在 0.01 到 2 秒之间。'],
  ['action alpha must be within [0,1]','动作平滑参数必须在 0 到 1 之间。'],
  ['低电压保护中，请充电后重新使能。 Low battery protection is active.','低电压保护中，请充电后重新使能。','Low battery protection is active. Recharge before enabling torque.'],
  ['IMU 标定文件无效或为旧版。请在 9527 的 Control 页重新标定 IMU。','IMU 标定文件无效或为旧版，请重新标定 IMU。','The IMU calibration file is invalid or outdated. Calibrate the IMU again.'],
  ['STM32 未确认舵机使能，请重新点击「站起来」。','STM32 未确认舵机使能，请重新发送动作指令。','STM32 did not confirm torque enable. Send the command again.'],
  ['鸭子正在准备动作，请稍等。','小鸭正在准备动作，请稍等。','Duck is preparing an action. Please wait.']
].map(([original,zh,en=original])=>[original,[en,zh]]));
function localizeMessage(message){
  if(!message)return '';
  for(const [prefix,zh] of [['Previous calibration kept. ','已保留上一次标定结果。'],['Motion command failed: ','运动指令失败。']]){
    if(message.startsWith(prefix))return t(prefix,zh)+localizeMessage(message.slice(prefix.length));
  }
  const remaining=message.match(/^旧版软件零位.*尚未完成的 ID：([\d, ]+)。/);
  if(remaining)return t(`Set the mechanical centers on the Calibration page. Remaining servo IDs ${remaining[1]}.`,`请先在标定页设置舵机机械中位。未完成的舵机 ID ${remaining[1]}。`);
  const rollerRange=message.match(/^roller wz must be between (-?[\d.]+) and (-?[\d.]+)$/);
  if(window.DuckPanelLanguage.chinese&&rollerRange)return `滑行转向速度 ωz 必须在 ${rollerRange[1]} 到 ${rollerRange[2]} 之间。`;
  return t(...(serverMessages.get(message)||[message,message]));
}
function requestErrorText(error){
  if(error instanceof TypeError||error instanceof SyntaxError)return t('Could not contact Duck. Check the connection and try again.','暂时无法连接小鸭，请检查连接后重试。');
  return localizeMessage(error.message);
}
// Settings and diagnostics only: driving, posture and head control live in the /IOTCONNECT Solution
// (cloud or Bluetooth), so this page sends no motion commands.
let statusBusy=false;
let imuCalibrationActive=false, imuCalibrationBusy=false, imuCalibrationError=null, imuReady=false;
let imuState=null, controlModeAvailable=true;
async function post(path, body){const r=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const x=await r.json();if(!r.ok)throw new Error(typeof x.detail==='string'&&x.detail?x.detail:'Request failed.');return x;}
function showError(e){setText('message',()=>requestErrorText(e));}
async function setMode(mode){try{await post('mode',{mode});setText('message',()=>t('Mode updated','模式已更新'));}catch(e){showError(e);}}
$('stop').onclick=()=>setMode('off');
['leg-alpha','head-alpha'].forEach(id=>$(id).onchange=()=>post('filter',{leg:+$('leg-alpha').value,head:+$('head-alpha').value}).catch(showError));
const actionInputs=[['action-scale','action_scale'],['leg-alpha','action_alpha'],['head-alpha','action_alpha_head']];
actionInputs.forEach(([id])=>$(id).oninput=()=>$(id+'-value').textContent=(+$(id).value).toFixed(2));
function showActionSettings(settings){
  if(!settings)return;
  actionInputs.forEach(([id,key])=>{if(document.activeElement!==$(id)&&settings[key]!=null){$(id).value=settings[key];$(id+'-value').textContent=(+$(id).value).toFixed(2);}});
}
$('action-scale').onchange=()=>post('action-scale',{scale:+$('action-scale').value}).catch(showError);
const imuFilters=[['gyro-alpha','gyro_alpha'],['gravity-tau','gravity_tau_s']];
imuFilters.forEach(([id,key])=>{
  const input=$(id),output=$(id+'-value');
  input.oninput=()=>output.textContent=(+input.value).toFixed(2);
  input.onchange=()=>post('imu-filter',{[key]:+input.value}).catch(showError);
});
let gainCheckDone = false, gainCheckBusy = false, gainCheckAfter = 0;
let overcurrentCheckBusy = false, overcurrentCheckAfter = 0, overcurrentCheckedIds = '';
const lowOvercurrent = new Map();
window.addEventListener('pageshow', event => {
  if (event.persisted) {
    overcurrentCheckedIds = '';
    overcurrentCheckAfter = 0;
    lowOvercurrent.clear();
  }
});

function showStartupWarnings() {
  $('startup-check').hidden = $('gain-check-warning').hidden && $('imu-check-warning').hidden
    && $('overcurrent-check-warning').hidden;
}

async function checkRuntimeGains() {
  gainCheckBusy = true;
  try {
    const response = await fetch('/api/servo/gain-check', {cache:'no-store', signal:AbortSignal.timeout(2000)});
    if (!response.ok) return;
    const result = await response.json();
    if (result.state !== 'checked' || !Array.isArray(result.mismatches)) return;
    gainCheckDone = true;
    const ids = result.mismatches.map(({id,kp,kd}) => `ID ${id} (${kp} / ${kd})`).join(', ');
    if (ids) {
      setText('gain-check-text', () => t('Runtime KP/KD differs from 5 / 10 on', '运行 KP/KD 与 5 / 10 不一致的舵机') + ' · ' + ids);
      $('gain-check-warning').hidden = false;
      showStartupWarnings();
    }
  } catch (_) {
    // The next eligible status update retries the read.
  } finally {
    gainCheckBusy = false;
    gainCheckAfter = performance.now() + 3000;
  }
}

async function checkOvercurrent() {
  overcurrentCheckBusy = true;
  try {
    const response = await fetch('/api/servo/overcurrent-check', {cache:'no-store', signal:AbortSignal.timeout(2000)});
    if (!response.ok) return;
    const result = await response.json();
    if (result.state !== 'checked' || !Array.isArray(result.checked_ids) || !Array.isArray(result.low_thresholds)) return;
    for (const id of result.checked_ids) lowOvercurrent.delete(id);
    for (const {id,current_a} of result.low_thresholds) lowOvercurrent.set(id, current_a);
    overcurrentCheckedIds = result.checked_ids.join(',');
  } catch (_) {
    // The next eligible status update retries the read.
  } finally {
    overcurrentCheckBusy = false;
    overcurrentCheckAfter = performance.now() + 3000;
  }
}

function updateStartupChecks(status) {
  const missingImu = imuReady && imuState && !imuState.calibrated && !imuState.active;
  $('imu-check-warning').hidden = !missingImu;
  if (missingImu) {
    const invalid = imuState.state === 'error';
    setText('imu-check-text', () => invalid
      ? t('IMU online. No valid calibration is loaded.', 'IMU 在线，当前没有有效的标定。')
      : t('IMU online. Calibration has not been saved.', 'IMU 在线，尚未保存标定。'));
  }
  const servoIds = status.servo_ids || [];
  const low = servoIds.filter(id => lowOvercurrent.has(id)).map(id => `ID ${id} (${lowOvercurrent.get(id)} A)`);
  $('overcurrent-check-warning').hidden = !low.length;
  if (low.length) {
    setText('overcurrent-check-text', () => t(
      `Low overcurrent threshold · ${low.join(', ')}. Recommended setting is 2 A.`,
      `过流保护阈值偏低 · ${low.join('、')}。建议设为 2 A。`));
  }
  showStartupWarnings();
  if (document.hidden || gainCheckBusy || overcurrentCheckBusy || imuState?.active
      || status.feedback_age_ms == null || status.feedback_age_ms >= 150
      || status.enabled !== false || !['off','shadow'].includes(status.mode)) return;
  const now = performance.now();
  if (!gainCheckDone && now >= gainCheckAfter && servoIds.length === 15) {
    void checkRuntimeGains();
  } else if (servoIds.length && now >= overcurrentCheckAfter && servoIds.join(',') !== overcurrentCheckedIds) {
    void checkOvercurrent();
  }
}

function showImuCalibration(){
  imuCalibrationActive=!!imuState?.active;
  const busy=imuCalibrationBusy||imuCalibrationActive;
  $('imu-calibrate').disabled=busy||!imuReady||!controlModeAvailable||!imuState;
  $('imu-reset').disabled=busy||!imuReady||!controlModeAvailable||!imuState||(!imuState.calibrated&&imuState.state!=='error');
  const percent=Math.round((imuState?.progress||0)*100);
  setText('imu-calibrate',()=>imuCalibrationActive?t(`Calibrating… ${percent}%`,`正在标定… ${percent}%`):t('Calibrate IMU','标定 IMU'));
  $('imu-calibration-progress').hidden=!imuCalibrationActive;
  $('imu-calibration-progress').value=imuState?.progress||0;
  const failed=!!imuCalibrationError||imuState?.state==='error';
  $('imu-calibration-status').classList.toggle('error',failed);
  const seconds=imuState?.seconds??1.5;
  setText('imu-calibration-status',()=>{
    const description=imuCalibrationActive
      ?t(`Keep the board still. Calibrating for ${seconds} seconds…`,`请保持主板静止，正在采样 ${seconds} 秒…`)
      :imuCalibrationError?requestErrorText(imuCalibrationError):localizeMessage(imuState?.message);
    return description||(failed?t('IMU calibration failed. Try again.','IMU 标定失败，请重试。')
      :t('Reading calibration status…','正在读取标定状态…'));
  });
}
for(const [id,action]of [['imu-calibrate','start'],['imu-reset','reset']])$(id).onclick=async()=>{
  if(imuCalibrationBusy||imuCalibrationActive||!imuReady||!controlModeAvailable||!imuState)return;
  imuCalibrationBusy=true;imuCalibrationError=null;showImuCalibration();
  try{
    await post('mode',{mode:'off'});
    imuState=await post('imu-calibration',{action});
  }catch(e){imuCalibrationError=e;}
  finally{imuCalibrationBusy=false;showImuCalibration();}
};
window.addEventListener('keydown',e=>{
  if(e.defaultPrevented||e.code!=='Space')return;
  if(e.target===$('language')||e.target.closest?.('input, button, select, textarea'))return;
  e.preventDefault();$('stop').click();
});
setInterval(async()=>{if(statusBusy||document.hidden)return;statusBusy=true;try{
const r=await fetch('/api/status');
if(!r.ok)throw new Error('Could not read robot status.');
const s=await r.json();
setText('message',()=>localizeMessage(s.last_error)||(s.control_ready?t('Robot ready','小鸭已就绪'):t('Waiting for robot…','等待小鸭就绪…')));
controlModeAvailable=!['calibrate','servo_debug'].includes(s.mode);
imuCalibrationActive=!!s.imu_calibration?.active;
imuState=s.imu_calibration||null;
imuReady=!!s.imu_ok&&s.feedback_age_ms!=null&&s.feedback_age_ms<150;
updateStartupChecks(s);
setText('action-profile',()=>s.roller?.enabled?t('Skating','滑行'):t('Walking / other models','行走 / 其他模型'));
showActionSettings(s.deployment);
imuFilters.forEach(([id,key])=>{if(document.activeElement!==$(id)&&s.deployment?.[key]!=null){$(id).value=s.deployment[key];$(id+'-value').textContent=(+$(id).value).toFixed(2);}});
showImuCalibration();
for(const [id,values]of [['acc-values',s.acc_corrected||s.acc],['gyro-values',s.gyro_corrected||s.gyro],['gravity-values',s.gravity],['acc-raw-values',s.acc],['gyro-raw-values',s.gyro]])$(id).textContent=values?values.map(x=>x.toFixed(3)).join(' / '):'—';
setText('command-health',()=>s.control_ready?t('Controls ready.','控制已就绪。'):t('Waiting for feedback.','等待反馈。'));
if(s.angles)$('joints').innerHTML=s.motors.map((id,i)=>`<tr class="${s.servo_ids.includes(id)?'':'missing'}"><td>${id}</td><td>${s.angles[i].toFixed(1)}</td><td>${s.targets[i].toFixed(1)}</td></tr>`).join('');
}catch(e){showError(e);}finally{statusBusy=false;}},250);
