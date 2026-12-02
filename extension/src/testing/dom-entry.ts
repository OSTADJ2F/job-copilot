import * as actions from "../content/actions";
import * as detect from "../content/detect";
import * as fill from "../content/fill";
import * as mark from "../content/mark";
import * as pagetext from "../content/pagetext";
import * as session from "../content/session";
import * as questions from "../panel/questions";
import * as panelCover from "../panel/cover";
import * as panelResume from "../panel/resume";
import * as snapshot from "../content/snapshot";
import * as upload from "../content/upload";
import { waitForNewText } from "../content/wait";
import { RequestTracker } from "../background/requests";
import * as bgCover from "../background/cover";
import * as bgResume from "../background/resume";
import * as bg from "../background/session";
import * as tabs from "../background/tabs";

const { isInFlight, requestKey } = tabs;
(window as any).__jc = {
  actions, bg, bgCover, bgResume, detect, fill, mark, pagetext, panelCover, panelResume, questions, session, snapshot, tabs, upload, RequestTracker,
  waitForNewText, isInFlight, requestKey,
};
