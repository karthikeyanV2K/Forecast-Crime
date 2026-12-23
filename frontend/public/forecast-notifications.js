// Display explicitly requested local notifications. No push subscription,
// network interception, offline caching, credential handling, or scheduler.
self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil((async () => {
    const tabs = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const tab = tabs.find(client => new URL(client.url).origin === self.location.origin);
    if (tab) return tab.focus();
    return self.clients.openWindow(event.notification.tag.startsWith("area-advisory-") ? "/#area-advisories" : "/hourly#audit");
  })());
});
