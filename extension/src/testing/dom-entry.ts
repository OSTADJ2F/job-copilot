import * as actions from "../content/actions";
import * as detect from "../content/detect";
import * as fill from "../content/fill";
import * as mark from "../content/mark";
import * as pagetext from "../content/pagetext";
import * as snapshot from "../content/snapshot";
import { waitForNewText } from "../content/wait";
import { RequestTracker } from "../background/requests";
import { isInFlight, requestKey } from "../background/tabs";

(window as any).__jc = { actions, detect, fill, mark, pagetext, snapshot, RequestTracker, waitForNewText, isInFlight, requestKey };
