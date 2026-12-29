function registerServiceWorker(serviceWorkerFileName) {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker
      .register(serviceWorkerFileName)
      .then((registration) => {
        console.log("Service Worker registered with scope:", registration.scope);
      })
      .catch((error) => {
        console.log("Service Worker registration failed:", error);
      });
  }
}

function awakenServiceWorker() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.ready.then((registration) => {
      registration.active.postMessage({ type: "awaken" });
    });
  }
}

// sw.js and sw-fallback.js are part of the label-studio/label_studio/core/static/js/ directory
// and are copied with the rest of the static files when running `python manage.py collectstatic`
// Classroom media uses session-authenticated requests, not presigned URLs.
// Keep the worker out of classroom navigation, including WebKit reloads.
if (!window.APP_SETTINGS?.schoolRole) {
  registerServiceWorker("/sw.js");

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      awakenServiceWorker();
    }
  });
}
