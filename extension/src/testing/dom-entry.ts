import * as actions from "../content/actions";
import * as detect from "../content/detect";
import * as fill from "../content/fill";
import * as mark from "../content/mark";
import * as pagetext from "../content/pagetext";
import * as session from "../content/session";
import * as questions from "../panel/questions";
import * as snapshot from "../content/snapshot";
import { waitForNewText } from "../content/wait";
import { RequestTracker } from "../background/requests";
import * as bg from "../background/session";
import * as tabs from "../background/tabs";

const { isInFlight, requestKey } = tabs;
(window as any).__jc = {
  actions, bg, detect, fill, mark, pagetext, questions, session, snapshot, tabs, RequestTracker, waitForNewText, isInFlight, requestKey,
};
