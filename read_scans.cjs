// Use local trained data only. Never request a model or send images over the network.
const fs = require("node:fs"), path = require("node:path");
const {createWorker, OEM} = require("tesseract.js");
async function run() {
  const directory = process.argv[2];
  ["hin", "eng"].forEach(code => {
    const dataDir = require("@tesseract.js-data/" + code).langPath;
    const n = code + ".traineddata.gz"; fs.copyFileSync(path.join(dataDir,n),path.join(directory,n));
  });
  const worker = await createWorker("hin+eng", OEM.LSTM_ONLY, {langPath: directory, cacheMethod:"none"});
  try {
    await worker.setParameters({tessedit_pageseg_mode:"3"});
    for (const file of fs.readdirSync(directory).filter(f => /^page\d+\.png$/.test(f))) {
      const name = path.join(directory, file);
      const result = await worker.recognize(fs.readFileSync(name));
      fs.writeFileSync(name + ".txt", result.data.text, "utf8");
    }
  } finally { await worker.terminate(); }
}
run().catch(() => {process.exitCode = 1;});
