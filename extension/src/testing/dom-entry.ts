import * as detect from "../content/detect";
import * as pagetext from "../content/pagetext";
import { waitForNewText } from "../content/wait";
import { RequestTracker } from "../background/requests";
import { isInFlight, requestKey } from "../background/tabs";

(window as any).__jc = { detect, pagetext, RequestTracker, waitForNewText, isInFlight, requestKey };
