/** Known controller schemas exercised by the isolated Chromium fixtures. */
import {strict as assert} from "node:assert";

export const previous=Object.freeze({
  dev7:8001, dev8:8002, dev9:8003, dev10:8004, dev11:8005, dev12:8005,
  dev13:8006, dev14:8006, dev15:8007, dev16:8008, dev17:8008, dev18:8009, dev19:8009, dev20:8009, dev21:8010, dev22:8010, dev23:8011, dev24:8011, dev25:8011, dev26:8011, dev27:8011, dev28:8011, dev29:8011, dev30:8011, dev31:8011, dev32:8011
});
export const current=8011;

export function controllerArgs(args) {
  const releases=[],restores=[],entries=[];
  for (const arg of args) {
    if (arg.startsWith("--restore-") && Object.hasOwn(previous,arg.slice(10))) {
      restores.push(arg.slice(10));
    } else if (arg.startsWith("--") && Object.hasOwn(previous,arg.slice(2))) {
      releases.push(arg.slice(2));
    } else {
      assert(arg==="--source" || (arg && !arg.startsWith("-")),"Unknown check argument");
      entries.push(arg);
    }
  }
  assert(releases.length<=1 && restores.length<=1 && entries.length<=1,"Duplicate check argument");
  return {releases,restores,entryArg:entries[0]};
}

export function browserOptions(minimum,{allowExpiry=false}={}) {
  const args=process.argv.slice(2);
  const source=args.includes("--source");
  const installed=args.includes("--require-wheel");
  const expiry=args.includes("--expiry");
  const older=args.filter(x=>Object.hasOwn(previous,x.slice(2)) && x.startsWith("--"));
  assert(source!==installed && (!expiry || allowExpiry) && older.length<=1);
  assert(args.length===1+Number(expiry)+older.length,"Unknown or duplicate check argument");
  if (older.length) {
    assert(Number(older[0].slice(5))>=minimum,"Select a supported older installation");
  }
  return {source,expiry,older,schema:older.length?previous[older[0].slice(2)]:current};
}
