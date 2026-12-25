/**
 * Formularly — plugin load announcements.
 *
 * The bundled example plugin registers quietly at start-up. A plugin the user
 * loads is announced once per page session, so the notice never repeats on
 * every new window.
 */
export function createPluginAnnouncer({ toast, seen } = {}) {
  const announced = seen instanceof Set ? seen : new Set();
  return {
    /** Announce one plugin by manifest; returns false when already announced. */
    announce(manifest) {
      const id = manifest?.id || manifest?.name || '';
      if (!id || announced.has(id)) return false;
      announced.add(id);
      const name = manifest?.name || id;
      if (typeof toast === 'function') toast(`Plugin loaded: ${name}`, 'success');
      return true;
    },
    hasAnnounced(id) { return announced.has(id); },
  };
}

export default { createPluginAnnouncer };
