// Отдельный документ без доступа к сессии Mini App. Координаты SDK идут в порядке [lon, lat].
async function startMap(key, initial, notify) {
  const script = document.createElement('script');
  script.src =
    'https://api-maps.yandex.ru/v3/?' + new URLSearchParams({ apikey: key, lang: 'ru_RU' });
  await new Promise((resolve, reject) => {
    script.onload = resolve;
    script.onerror = reject;
    document.head.append(script);
  });
  const sdk = window.ymaps3;
  await sdk.ready;
  const center = initial ? [initial.lon, initial.lat] : [60.6, 56.84];
  const map = new sdk.YMap(document.getElementById('map'), {
    location: { center, zoom: initial ? 17 : 10 },
    // На узких экранах кнопка открытия Карт перекрывает условия использования внизу.
    distributionPosition: 'top left',
  });
  map.addChild(new sdk.YMapDefaultSchemeLayer());
  map.addChild(new sdk.YMapDefaultFeaturesLayer());
  let marker;
  function showPin(coordinates) {
    if (marker) {
      marker.update({ coordinates });
    } else {
      const pin = document.createElement('div');
      pin.className = 'pin';
      marker = new sdk.YMapMarker({ coordinates }, pin);
      map.addChild(marker);
    }
  }
  if (initial) showPin(center);
  map.addChild(
    new sdk.YMapListener({
      layer: 'any',
      onClick: (_, { coordinates }) => {
        const [lon, lat] = coordinates;
        showPin(coordinates);
        notify({ type: 'map-select', lat, lon });
      },
    }),
  );
  notify({ type: 'map-ready' });
}

function init(event) {
  if (
    window.parent === window ||
    event.source !== window.parent ||
    event.origin === 'null' ||
    event.origin === window.location.origin ||
    event.data?.type !== 'init-map'
  )
    return;
  const parentUrl = new URL(event.origin);
  if (parentUrl.protocol !== location.protocol || parentUrl.hostname !== location.hostname) return;
  if (parentUrl.protocol === 'https:' && parentUrl.port) return;
  window.removeEventListener('message', init);
  const notify = (message) => window.parent.postMessage(message, event.origin);
  startMap(event.data.key, event.data.initial, notify).catch(() => notify({ type: 'map-error' }));
}
window.addEventListener('message', init);
