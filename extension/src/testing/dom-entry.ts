import * as detect from "../content/detect";
import * as pagetext from "../content/pagetext";
import { RequestTracker } from "../background/requests";

(window as any).__jc = { detect, pagetext, RequestTracker };
