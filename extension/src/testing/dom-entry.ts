import * as actions from "../content/actions";
import * as detect from "../content/detect";
import * as fill from "../content/fill";
import * as ownership from "../content/ownership";
import * as mark from "../content/mark";
import * as pagetext from "../content/pagetext";
import * as settle from "../content/settle";
import * as watcher from "../content/watcher";
import * as scan from "../content/scan";
import * as questions from "../panel/questions";
import * as panelRecord from "../panel/record";
import * as panelCover from "../panel/cover";
import * as panelJobs from "../panel/jobs";
import * as panelSite from "../panel/site";
import * as status from "../shared/status";
import * as bgPause from "../background/pause";
import * as bgUtil from "../background/util";
import * as bgDocs from "../background/documents";
import * as undo from "../content/undo";
import * as activity from "../background/activity";
import * as panelResume from "../panel/resume";
import * as snapshot from "../content/snapshot";
import * as submit from "../content/submit";
import * as upload from "../content/upload";
import { waitForPosting } from "../content/wait";
import { RequestTracker } from "../background/requests";
import * as bgCover from "../background/cover";
import * as bgRecord from "../background/record";
import * as bgResume from "../background/resume";
import * as orch from "../background/orchestrator";
import * as siteId from "../background/site-identity";
import * as tabs from "../background/tabs";
import * as settings from "../shared/settings";
import * as sig from "../shared/sig";
import * as ledger from "../background/ledger";
import * as policy from "../background/policy";
import * as linking from "../background/linking";
import * as bgSettings from "../background/settings";
import * as contentSettings from "../content/settings";

const { isInFlight, requestKey } = tabs;
(window as any).__jc = {
  actions, activity, ownership, settings, sig, ledger, policy, linking, bgSettings, contentSettings, orch, bgCover, bgPause, bgRecord, bgResume, bgUtil, bgDocs, siteId, detect, fill, mark, pagetext, panelCover, panelJobs, panelSite, status, panelRecord, panelResume, questions, settle, watcher, scan, snapshot, submit, tabs, undo, upload, RequestTracker,
  waitForPosting, isInFlight, requestKey,
};
