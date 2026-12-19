import {call} from "./api.js";
import {notice} from "./dialogs.js";

/** Keep one redacted page and a stack of small, cursor-bound bookmarks. */
export class LogPages {
  constructor() {
    /** @type {{before:number;anchor:string}[]} */
    this.path=[];
    /** @type {LogView|null} */
    this.page=null;
  }

  reset() {
    this.path=[];
    this.page=null;
  }

  /** @param {LogView} latest */
  view(latest) {
    return this.page || latest;
  }

  /** @param {string} action @param {Detail} detail @param {"stdout"|"stderr"} stream @param {string} query */
  async turn(action,detail,stream,query) {
    const run=detail.run;
    const path=[...this.path];
    let log=this.view(detail.logs[stream]);
    if (action==="log-latest") {
      this.reset();
      return;
    }
    if (action==="log-newer") {
      path.pop();
      const key=path.at(-1);
      if (!key) { this.reset(); return; }
      log=await call("log-page",{run,stream,...key});
    } else {
      // Match locally against displayed text only. Never send the search term to the controller.
      const needle=action==="log-find"?query.trim().toLowerCase():"";
      const limit=needle?8:1;
      let count=0;
      while (log.before && log.anchor && count<limit) {
        const key={before:log.before,anchor:log.anchor};
        log=await call("log-page",{run,stream,...key});
        path.push(key);
        count++;
        if (!needle || log.text.toLowerCase().includes(needle)) break;
      }
      if (needle && !log.text.toLowerCase().includes(needle)) {
        notice(log.before?"已检查前 8 段，没有匹配。可继续往前查找。":"已到达最早的本机记录。");
      }
    }
    this.path=path;
    this.page=log;
  }
}
