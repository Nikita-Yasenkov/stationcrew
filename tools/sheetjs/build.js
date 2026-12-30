import { copyFileSync } from "node:fs";

const FROM = "node_modules/xlsx/", TO = "../../stationcrew/static/app/lib/";
copyFileSync(FROM + "dist/xlsx.full.min.js", TO + "xlsx.js");   // "full" also reads the letters of old .xls files
copyFileSync(FROM + "LICENSE", TO + "xlsx.LICENSE.txt");
