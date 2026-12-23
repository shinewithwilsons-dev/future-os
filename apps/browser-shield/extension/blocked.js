"use strict";
// The blocking rule sends dangerous pages here; the background worker remembers which site it was.
(async () => {
  const { host } = await chrome.runtime.sendMessage({ type: "danger" });
  if (host) document.getElementById("what").textContent = `${host} is known for malware, scams or fake downloads.`;
  document.getElementById("back").onclick = () => (history.length > 2 ? history.go(-2) : location.replace("about:blank"));
  document.getElementById("go").onclick = async () => {
    if (!host) return;
    await chrome.runtime.sendMessage({ type: "continue", host });
    location.replace(`https://${host}/`);
  };
})();
