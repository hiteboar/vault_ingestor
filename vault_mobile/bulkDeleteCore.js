async function runBulkDelete(ids, deleteOne, onProgress) {
  const safeIds = Array.isArray(ids) ? ids : [];
  const deletedIds = [];
  const failed = [];
  const total = safeIds.length;

  if (total === 0) {
    return { deletedIds, failed };
  }

  for (let i = 0; i < total; i++) {
    const id = safeIds[i];
    try {
      await deleteOne(id);
      deletedIds.push(id);
    } catch (err) {
      const errorMsg = err instanceof Error ? err.message : String(err);
      failed.push({ id, error: errorMsg });
    }

    if (typeof onProgress === 'function') {
      try {
        onProgress({
          done: i + 1,
          total,
          deletedIds: [...deletedIds],
          failedIds: failed.map(f => f.id)
        });
      } catch (progErr) {
        // Ignorar errores en la función de progreso para no alterar el flujo principal
      }
    }
  }

  return { deletedIds, failed };
}

module.exports = { runBulkDelete };
