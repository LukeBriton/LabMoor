import {call} from "./api.js";
import {button,bytes,html,icon,mount,time,transferBytes} from "./common.js";
import {notice} from "./dialogs.js";

/** @typedef {{
 *   task: (work:()=>Promise<void>)=>Promise<void>,
 *   occupied: ()=>boolean,
 *   viewing: (run:string)=>boolean,
 *   reload: ()=>Promise<void>
 * }} Hooks */

/** A continuation only exists in this tab, in memory, after a positive decision. */
export class Transfers {
  /** @param {Hooks} hooks */
  constructor(hooks) {
    this.hooks=hooks;
    /** @type {Transfer|null} */
    this.current=null;
    this.timer=0;
    this.reading=false;
  }

  /** @param {Transfer} item */
  start(item) {
    this.stop();
    this.current=item;
    if (!this.present(item)) { this.stop(); return; }
    this.draw();
    this.schedule(0);
  }

  /** @param {Transfer} item */
  present(item) {
    return this.current===item && document.visibilityState==="visible" && this.hooks.viewing(item.run);
  }

  /** @param {Transfer} item */
  retire(item) {
    // The server also expires unused decisions. Never retry a lost or interrupted step.
    if (item.ticket) void call("stop",{ticket:item.ticket}).catch(()=>{});
  }

  stop() {
    window.clearTimeout(this.timer);
    const item=this.current;
    this.current=null;
    if (item && !this.reading) this.retire(item);
    this.draw();
  }

  /** @param {number} delay */
  schedule(delay) {
    window.clearTimeout(this.timer);
    this.timer=window.setTimeout(()=>{
      const item=this.current;
      if (!item || !this.present(item)) { this.stop(); return; }
      if (this.hooks.occupied()) { this.schedule(200); return; }
      void this.hooks.task(()=>this.next(item));
    },delay);
  }

  /** @param {Transfer} item */
  async next(item) {
    if (!this.present(item) || !item.ticket) return;
    this.reading=true;
    this.draw();
    try {
      const step=await call("pull",{ticket:item.ticket});
      this.reading=false;
      if (!this.present(item)) {
        this.retire(step);
        if (this.current===item) this.stop();
        return;
      }
      this.current=step.ticket ? step : null;
      await this.hooks.reload();
      if (step.ticket && this.present(step)) this.schedule(step.interval*1000+100);
      else if (!step.ticket) notice(outcome(step));
    } catch (error) {
      this.reading=false;
      if (!this.current) return;
      this.stop();
      try { await this.hooks.reload(); } catch { /* retain the original error */ }
      throw error;
    }
  }

  draw() {
    const target=document.getElementById("transfer");
    if (!target) return;
    const item=this.current;
    target.hidden=!item;
    if (!item) { target.replaceChildren(); return; }
    const hint=this.reading ? "正在读取" : item.mode==="follow" ? "至少间隔 "+item.interval+" 秒" : "继续取回";
    mount(target,html`<div class="transfer-line">
      <div class="inline">${icon(item.mode==="follow"?"pulse":"down")}
        <strong>${item.mode==="follow"?"限时跟踪中":item.mode==="download"?"分段取回中":"补齐文件中"}</strong>
        ${item.mode==="download" && html`<span>${transferBytes(item.offset,item.size)} / ${transferBytes(item.size,item.offset)}</span>`}
        <span role="status">已读 ${bytes(item.bytes)} · ${item.completed} / ${item.rounds} 轮</span>
        <span class="micro">${hint} · 截止 ${time(item.expires)}</span>
      </div>
      ${button("stop-transfer",item.mode==="download"?"暂停取回":"停止读取","stop","small")}
    </div>`);
  }
}

/** @param {Transfer} item */
function outcome(item) {
  const labels={
    CONTINUE:"正在读取",STOPPED:"已停止读取",VERIFIED:"所选文件已完整核验",
    TERMINAL:"实验已结束，可在结果文件中补齐余下内容",
    LIMIT:"已到批准轮数，进度已保存",EXPIRED:"批准的读取时段已结束",
    RECONCILE:"实验状态需核对，已停止跟踪"
  };
  return labels[item.outcome]+" · "+bytes(item.bytes);
}
