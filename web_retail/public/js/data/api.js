// 화면 코드는 이 파일만 import 한다. 설정이 있으면 Firestore, 없으면 데모(가짜 데이터).
import { DEMO } from "../config.js";
import * as real from "./firestore-api.js";
import * as mock from "./mock-api.js";

export const api = DEMO ? mock : real;
