// Test doubles for the Word and PowerPoint Office.js hosts and a small DOM stand-in.
// Only the methods used by office/shared/selection-office.js, word-addin.js and
// calc-panel.js are implemented. Every recorded call is exposed on `calls`.

export function createMiniDocument(initialValues = {}) {
  const elements = new Map();
  const docListeners = new Map();

  function makeElement(id, value = '') {
    const listeners = new Map();
    const el = {
      id,
      value,
      textContent: '',
      innerHTML: '',
      className: '',
      disabled: false,
      hidden: false,
      dataset: {},
      style: {},
      children: [],
      _focused: false,
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      removeEventListener(type, fn) {
        const list = listeners.get(type) || [];
        const idx = list.indexOf(fn);
        if (idx >= 0) list.splice(idx, 1);
      },
      dispatch(type, ev = {}) {
        const event = { preventDefault() {}, stopPropagation() {}, target: el, ...ev };
        for (const fn of [...(listeners.get(type) || [])]) fn(event);
        return event;
      },
      click() { return el.dispatch('click'); },
      focus() { el._focused = true; },
      select() { el._selected = true; },
      setAttribute(k, v) { el[k] = v; },
      getAttribute(k) { return el[k] ?? null; },
      appendChild(child) { el.children.push(child); return child; },
      remove() {},
      querySelector() { return null; },
      querySelectorAll() { return []; },
    };
    return el;
  }

  for (const [id, value] of Object.entries(initialValues)) elements.set(id, makeElement(id, value));

  const doc = {
    elements,
    body: { appendChild() {}, removeChild() {} },
    createElement(tag) { return makeElement('__' + tag); },
    getElementById(id) { return elements.get(id) || null; },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = docListeners.get(type) || [];
      const idx = list.indexOf(fn);
      if (idx >= 0) list.splice(idx, 1);
    },
    dispatch(type, ev = {}) {
      const event = { preventDefault() {}, stopPropagation() {}, ...ev };
      for (const fn of [...(docListeners.get(type) || [])]) fn(event);
      return event;
    },
    execCommand() { return false; },
  };
  return doc;
}

// ---------------------------------------------------------------------------
// Word host
// ---------------------------------------------------------------------------

/**
 * options:
 *   selectionText   plain text returned by Range.text
 *   selectionOoxml  Flat OPC string returned by Range.getOoxml()
 *   contentControl  { id, tag, title, type, ooxml } or null
 *   customXml       array of { id, namespaceUri, xml }
 */
export function createWordHost(options = {}) {
  const calls = {
    insertedOoxml: [],
    insertedFiles: [],
    insertedPictures: [],
    contentControls: [],
    customXmlAdded: [],
    syncs: 0,
  };
  const customXml = (options.customXml || []).map((p, i) => ({ id: p.id || `part-${i}`, ...p }));
  let selectionText = options.selectionText ?? '';
  let selectionOoxml = options.selectionOoxml ?? '';
  let contentControl = options.contentControl ? { ...options.contentControl } : null;

  function makeRange() {
    return {
      insertContentControl() {
        const cc = {
          id: `cc-${calls.contentControls.length + 1}`, tag: '', title: '',
          delete() { calls.deletedControls = (calls.deletedControls || 0) + 1; },
        };
        calls.contentControls.push(cc);
        return cc;
      },
      insertFileFromBase64(base64, location) {
        calls.insertedFiles.push({ base64, location });
        return makeRange();
      },
      insertInlinePictureFromBase64(base64, location) {
        const paragraph = { alignment: 'Left', load() {} };
        const picture = {
          base64, location, altTextDescription: '', altTextTitle: '', paragraph,
          load() {},
        };
        calls.insertedPictures.push(picture);
        return picture;
      },
    };
  }

  function makeCustomXmlPart(entry) {
    if (!entry) {
      return {
        isNullObject: true,
        load() {},
      };
    }
    return {
      isNullObject: false,
      id: entry.id,
      namespaceUri: entry.namespaceUri,
      load() {},
      getXml() { return { value: entry.xml }; },
      setXml(xml) { entry.xml = xml; },
    };
  }

  function makeSelection() {
    const selection = {
      text: selectionText,
      load() {},
      getOoxml() { return { value: selectionOoxml }; },
      insertOoxml(flat, location) {
        calls.insertedOoxml.push({ flat, location });
        return makeRange();
      },
      insertFileFromBase64(base64, location) {
        calls.insertedFiles.push({ base64, location });
        return makeRange();
      },
      insertInlinePictureFromBase64(base64, location) {
        const paragraph = { alignment: 'Left', load() {} };
        const picture = {
          base64, location, altTextDescription: '', altTextTitle: '', paragraph,
          load() {},
        };
        calls.insertedPictures.push(picture);
        return picture;
      },
    };
    selection.inlinePictures = {
      items: (options.inlinePictures || []).map((pic) => ({
        altTextDescription: pic.altTextDescription || '',
        altTextTitle: pic.altTextTitle || '',
        base64: pic.base64 || '',
        load() {},
        getBase64ImageSrc() { return { get value() { return pic.base64 || ''; } }; },
      })),
      load() {},
    };
    if (contentControl) {
      const cc = {
        isNullObject: false,
        id: contentControl.id || 'cc-existing',
        tag: contentControl.tag || '',
        title: contentControl.title || 'Equation',
        type: contentControl.type || 'RichText',
        load() {},
        getOoxml() { return { value: contentControl.ooxml || '' }; },
      };
      selection.parentContentControlOrNullObject = cc;
    } else {
      selection.parentContentControlOrNullObject = {
        isNullObject: true,
        load() {},
      };
    }
    return selection;
  }

  const document = {
    getSelection: makeSelection,
    contentControls: {
      getByTag(tag) {
        const items = [];
        if (contentControl && contentControl.tag === tag) {
          items.push({
            id: contentControl.id || 'cc-existing',
            tag: contentControl.tag,
            title: contentControl.title || 'Equation',
            type: contentControl.type || 'RichText',
            load() {},
            getOoxml() { return { value: contentControl.ooxml || '' }; },
            insertOoxml(flat, location) {
              calls.insertedOoxml.push({ flat, location });
              contentControl.ooxml = flat;
            },
          });
        }
        return { items, load() {} };
      },
    },
    customXmlParts: {
      getByNamespace(ns) {
        return {
          getOnlyItemOrNullObject() {
            const entry = customXml.find(p => p.namespaceUri === ns);
            return makeCustomXmlPart(entry);
          },
        };
      },
      add(xml) {
        calls.customXmlAdded.push(xml);
        const m = /xmlns:eqe="([^"]+)"/.exec(xml);
        const entry = { id: `added-${calls.customXmlAdded.length}`, namespaceUri: m ? m[1] : '', xml };
        customXml.push(entry);
        return makeCustomXmlPart(entry);
      },
    },
  };

  const context = {
    document,
    async sync() { calls.syncs++; },
  };

  return {
    calls,
    customXml,
    context,
    Word: {
      run: async (fn) => fn(context),
      InsertLocation: { replace: 'Replace', after: 'After', before: 'Before' },
    },
    setSelection({ text = selectionText, ooxml = selectionOoxml } = {}) {
      selectionText = text;
      selectionOoxml = ooxml;
    },
    setContentControl(cc) { contentControl = cc ? { ...cc } : null; },
  };
}

// ---------------------------------------------------------------------------
// PowerPoint host
// ---------------------------------------------------------------------------

/**
 * options:
 *   shapes  array of { id, name, text, tags?: { 'eqe.id': ..., 'eqe.rev': ... }, customXml?: { namespaceUri, xml } }
 */
export function createPowerPointHost(options = {}) {
  const calls = {
    insertedSlides: [],
    customXmlAdded: [],
    syncs: 0,
  };
  const presentationXml = (options.presentationXml || []).map((p, i) => ({ id: p.id || `pres-${i}`, ...p }));
  function makePresentationParts() {
    return {
      getByNamespace(ns) {
        return {
          getOnlyItemOrNullObject() {
            const entry = presentationXml.find(p => p.namespaceUri === ns);
            if (!entry) return { isNullObject: true, load() {}, getXml() { return { value: '' }; } };
            return {
              isNullObject: false, id: entry.id, namespaceUri: ns, load() {},
              getXml() { return { value: entry.xml }; },
              setXml(xml) { entry.xml = xml; },
            };
          },
        };
      },
      add(xml) {
        calls.customXmlAdded.push(xml);
        const m = /xmlns:eqe="([^"]+)"/.exec(xml);
        const entry = { id: `pres-part-${presentationXml.length + 1}`, namespaceUri: m ? m[1] : '', xml };
        presentationXml.push(entry);
        return { isNullObject: false, id: entry.id, namespaceUri: entry.namespaceUri, load() {}, getXml() { return { value: entry.xml }; }, setXml(next) { entry.xml = next; } };
      },
    };
  }
  const selectedSlideId = options.selectedSlideId || '256#1';
  const shapes = (options.shapes || []).map((s, i) => {
    const tags = s.tags || {};
    const customXml = s.customXml ? [s.customXml] : [];
    return {
      id: s.id || `shape-${i + 1}`,
      name: s.name || `Shape ${i + 1}`,
      tags: {
        add(key, value) { tags[key] = String(value); },
        getItemOrNullObject(key) {
          const has = Object.prototype.hasOwnProperty.call(tags, key);
          return {
            isNullObject: !has,
            key,
            value: has ? tags[key] : null,
            load() {},
          };
        },
      },
      customXmlParts: {
        getByNamespace(ns) {
          return {
            getOnlyItemOrNullObject() {
              const entry = customXml.find(p => p.namespaceUri === ns);
              if (!entry) return { isNullObject: true, load() {}, getXml() { return { value: '' }; } };
              return {
                isNullObject: false,
                id: 'shape-part-1',
                namespaceUri: ns,
                load() {},
                getXml() { return { value: entry.xml }; },
                setXml(xml) { entry.xml = xml; },
              };
            },
          };
        },
        add(xml) {
          const m = /xmlns:eqe="([^"]+)"/.exec(xml);
          const entry = { namespaceUri: m ? m[1] : '', xml };
          customXml.push(entry);
          return { isNullObject: false, id: `shape-part-${customXml.length}`, namespaceUri: entry.namespaceUri, load() {}, getXml() { return { value: entry.xml }; }, setXml(next) { entry.xml = next; } };
        },
      },
      textFrame: {
        textRange: {
          text: s.text ?? '',
          load() {},
        },
      },
    };
  });

  const context = {
    presentation: {
      getSelectedShapes() {
        return { items: shapes, load() {} };
      },
      getSelectedSlides() {
        return { items: [{ id: selectedSlideId, load() {} }], load() {} };
      },
      insertSlidesFromBase64(base64, opts) {
        calls.insertedSlides.push({ base64, options: opts });
      },
      customXmlParts: makePresentationParts(),
    },
    async sync() { calls.syncs++; },
  };

  return {
    calls,
    presentationXml,
    shapes,
    context,
    PowerPoint: {
      run: async (fn) => fn(context),
    },
  };
}

export function jsonResponse(payload, { ok = true, status = 200, statusText = 'OK' } = {}) {
  return {
    ok,
    status,
    statusText,
    async text() { return typeof payload === 'string' ? payload : JSON.stringify(payload); },
    async json() { return typeof payload === 'string' ? JSON.parse(payload) : payload; },
  };
}

export function binaryResponse(bytes, { ok = true, status = 200, headers = {} } = {}) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const lookup = new Map(Object.entries(headers).map(([k, v]) => [String(k).toLowerCase(), String(v)]));
  return {
    ok,
    status,
    statusText: 'OK',
    headers: { get(name) { return lookup.has(String(name).toLowerCase()) ? lookup.get(String(name).toLowerCase()) : null; } },
    async arrayBuffer() { return u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength); },
    async json() { return {}; },
  };
}
