// Trusted bootstrap only. Generated code is executed exclusively inside Worker.
addEventListener('message', function initialize(event) {
  if (parent === self || event.source !== parent || event.data?.type !== 'build') return;
  removeEventListener('message', initialize);
  const { id, source, code } = event.data;
  const blob = URL.createObjectURL(new Blob([source], { type: 'text/javascript' }));
  const worker = new Worker(blob);
  worker.onmessage = event => {
    parent.postMessage({ type: 'hidata-scene3d-built', id, payload: event.data }, '*');
    worker.terminate(); URL.revokeObjectURL(blob);
  };
  worker.onerror = () => {
    parent.postMessage({ type: 'hidata-scene3d-built', id, payload: { ok: false, error: '建模程序运行失败，请修复后重试' } }, '*');
    worker.terminate(); URL.revokeObjectURL(blob);
  };
  worker.postMessage({ code });
});
