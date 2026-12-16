// Tells the server that the user is active in the page (keys, clicks, the wheel, touches), at most
// every data-activity-interval seconds of #session_ended (base.html, activity_interval() of
// user_sessions.py), so a session of a computer that the user does not trust does not end while
// they work without requests, e.g. typing code or reading a statement. The status of the backends,
// which the pages ask for by themselves, does not count. When the session ended (an answer 401, or
// 400 if its CSRF token is gone), the page shows #session_ended, whose link comes back to this
// page after the login: the code typed stays in the browser (problem/drafts.js)

// Milliseconds to wait for the answer of a signal
const ACTIVITY_TIMEOUT = 10000;
// Events of the user that are activity, listened in the capture phase, before the page takes them
const ACTIVITY_EVENTS = ['keydown', 'pointerdown', 'wheel', 'touchstart'];

const notice = document.getElementById('session_ended');
// When the server got the last request of the user: the load of the page, and then each signal
let lastSignal = Date.now();
// True while a signal waits for its answer, and after the session ended
let waiting = false;

// Shows that the session ended, with the link to the login that comes back to this page
function showSessionEnded() {
  const link = notice.querySelector('a');
  const url = new URL(link.href);
  url.searchParams.set('next', `${window.location.pathname}${window.location.search}`);
  link.href = url.href;
  notice.hidden = false;
}

// Sends a signal of activity, unless one was sent less than the interval ago. The interval is read
// each time, in seconds
async function signalActivity() {
  const interval = Number(notice.dataset.activityInterval) * 1000;
  if (waiting || !Number.isFinite(interval) || Date.now() - lastSignal < interval) {
    return;
  }
  waiting = true;
  lastSignal = Date.now();
  try {
    const response = await fetch(notice.dataset.activityUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': notice.dataset.csrfToken },
      body: '{}',
      signal: AbortSignal.timeout(ACTIVITY_TIMEOUT),
    });
    if ([400, 401].includes(response.status)) {
      showSessionEnded();
      return;
    }
  } catch (error) {
    // Without connection, the activity after the interval tries again, and site.js shows that
    // the connection is lost
    console.warn(error);
  }
  waiting = false;
}

if (notice) {
  const options = { capture: true, passive: true };
  ACTIVITY_EVENTS.forEach((name) => document.addEventListener(name, signalActivity, options));
}
