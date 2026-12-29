// Service worker: o iPhone acorda este arquivo quando chega um aviso,
// mesmo com o app fechado.

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

// 1. Chegou um aviso: mostrar a notificação.
self.addEventListener("push", (e) => {
  let dados = {};
  try { dados = e.data.json(); } catch { /* aviso sem conteúdo válido */ }
  e.waitUntil(
    self.registration.showNotification(dados.titulo || "EMI’Stá em cartaz", {
      body: dados.texto || "Há uma novidade para você.",
      icon: "/icone-192.png",
      data: { url: dados.url || "/" },
    })
  );
});

// 2. Tocou na notificação: abrir a ficha indicada.
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "/", self.location.origin).href;
  e.waitUntil((async () => {
    const janelas = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (janelas.length) {
      janelas[0].postMessage({ abrir: url });
      return janelas[0].focus();
    }
    return self.clients.openWindow(url);
  })());
});
