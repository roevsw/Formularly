// Minimal Office.js host double injected into the task pane pages for the
// browser end-to-end checks. It records every call and keeps document,
// presentation and shape custom XML in memory so the real pane script can be
// driven through insert, load, update and metadata flows.
(function () {
  const config = window.__officeMockConfig || {};
  const state = window.__officeMockState = {
    host: config.host || 'Word',
    platform: config.platform || 'OfficeOnline',
    calls: {
      insertedFiles: [], insertedOoxml: [], insertedPictures: [], insertedSlides: [],
      contentControls: [], windows: [], syncs: 0,
    },
    customXml: [],
    presentationXml: [],
    selectedShapes: [],
    selectedSlideId: config.selectedSlideId || '256#42',
    selectionOoxml: config.selectionOoxml || '',
    selectionText: config.selectionText || '',
  };
  const maxVersions = Object.assign({ WordApi: 1.9, PowerPointApi: config.maxPptApi || 1.7 }, config.maxVersions || {});
  function namespaceOf(xml) {
    const m = /xmlns:eqe="([^"]+)"/.exec(String(xml));
    if (m) return m[1];
    if (String(xml).includes('urn:formularly:equation:1')) return 'urn:formularly:equation:1';
    if (String(xml).includes('urn:openmath:eq:1')) return 'urn:openmath:eq:1';
    return '';
  }
  function makePart(entry, collectionName) {
    return {
      id: entry.id,
      namespaceUri: entry.namespaceUri,
      load() {},
      getXml() { return { get value() { return entry.xml; } }; },
      setXml(xml) { entry.xml = String(xml); },
      delete() {
        const idx = state[collectionName].indexOf(entry);
        if (idx >= 0) state[collectionName].splice(idx, 1);
      },
    };
  }
  function makeCollection(collectionName) {
    return {
      getByNamespace(ns) {
        return {
          getOnlyItemOrNullObject() {
            const entry = state[collectionName].find(p => p.namespaceUri === ns);
            if (!entry) return { isNullObject: true, load() {}, getXml() { return { value: '' }; } };
            return Object.assign({ isNullObject: false }, makePart(entry, collectionName));
          },
        };
      },
      add(xml) {
        const text = String(xml);
        const entry = {
          id: `${collectionName}-part-${state[collectionName].length + 1}`,
          namespaceUri: namespaceOf(text), xml: text,
        };
        state[collectionName].push(entry);
        return Object.assign({ isNullObject: false }, makePart(entry, collectionName));
      },
    };
  }
  function makeShape(spec) {
    const tagMap = new Map(Object.entries(spec.tags || {}));
    const xml = (spec.customXml || []).map((p, i) => ({ id: `shape-${i}`, namespaceUri: p.namespaceUri, xml: p.xml }));
    const shape = {
      id: spec.id || 'shape-1',
      name: spec.name || 'Equation',
      _tags: tagMap,
      _customXml: xml,
      load() {},
      tags: {
        add(key, value) { tagMap.set(String(key), String(value)); },
        getItemOrNullObject(key) {
          const has = tagMap.has(String(key));
          return { isNullObject: !has, key: String(key), get value() { return has ? tagMap.get(String(key)) : null; }, load() {} };
        },
      },
      customXmlParts: {
        getByNamespace(ns) {
          return {
            getOnlyItemOrNullObject() {
              const entry = xml.find(p => p.namespaceUri === ns);
              if (!entry) return { isNullObject: true, load() {}, getXml() { return { value: '' }; } };
              return Object.assign({ isNullObject: false }, {
                id: entry.id, namespaceUri: entry.namespaceUri, load() {},
                getXml() { return { get value() { return entry.xml; } }; },
                setXml(next) { entry.xml = String(next); },
              });
            },
          };
        },
        add(value) {
          const text = String(value);
          const entry = { id: `shape-part-${xml.length + 1}`, namespaceUri: namespaceOf(text), xml: text };
          xml.push(entry);
          return { isNullObject: false, id: entry.id, namespaceUri: entry.namespaceUri, load() {}, getXml() { return { get value() { return entry.xml; } }; }, setXml(next) { entry.xml = String(next); } };
        },
      },
      textFrame: { textRange: { text: spec.text || '', load() {} } },
    };
    return shape;
  }
  state.setSelectedShape = function (spec) {
    state.selectedShapes = spec ? [makeShape(spec)] : [];
  };
  state.setSelectedShape(config.selectedShape || null);
  if (Array.isArray(config.customXml)) {
    for (const part of config.customXml) state.customXml.push({ id: `preset-${state.customXml.length}`, namespaceUri: part.namespaceUri, xml: part.xml });
  }
  if (Array.isArray(config.presentationXml)) {
    for (const part of config.presentationXml) state.presentationXml.push({ id: `preset-${state.presentationXml.length}`, namespaceUri: part.namespaceUri, xml: part.xml });
  }
  function makeRange() {
    return {
      insertOoxml(flat, location) { state.calls.insertedOoxml.push({ flat, location }); },
      insertFileFromBase64(base64, location) { state.calls.insertedFiles.push({ base64, location }); },
      insertInlinePictureFromBase64(base64, location) {
        const picture = {
          base64, location, altTextDescription: '', altTextTitle: '',
          paragraph: { alignment: 'Left', load() {} }, load() {},
        };
        state.calls.insertedPictures.push(picture);
        return picture;
      },
      insertContentControl() {
        const cc = { tag: '', title: '', delete() {} };
        state.calls.contentControls.push(cc);
        return cc;
      },
    };
  }
  function makeSelection() {
    return Object.assign(makeRange(), {
      text: state.selectionText,
      load() {},
      getOoxml() { return { get value() { return state.selectionOoxml; } }; },
      parentContentControlOrNullObject: { isNullObject: true, load() {} },
    });
  }
  const wordContext = {
    document: {
      getSelection: makeSelection,
      body: { getOoxml() { return { value: state.selectionOoxml }; } },
      contentControls: {
        getByTag() { return { items: [], load() {} }; },
        load() {},
      },
      customXmlParts: makeCollection('customXml'),
    },
    async sync() { state.calls.syncs += 1; },
  };
  const pptContext = {
    presentation: {
      getSelectedShapes() { return { items: state.selectedShapes, load() {} }; },
      getSelectedSlides() { return { items: [{ id: state.selectedSlideId, load() {} }], load() {} }; },
      insertSlidesFromBase64(base64, options) { state.calls.insertedSlides.push({ base64, options }); },
      customXmlParts: makeCollection('presentationXml'),
    },
    async sync() { state.calls.syncs += 1; },
  };
  window.Office = {
    onReady: async () => ({ host: state.host, platform: state.platform }),
    context: {
      platform: state.platform,
      requirements: {
        isSetSupported(name, version) {
          const max = maxVersions[name];
          return max != null && Number(version) <= Number(max);
        },
      },
    },
  };
  window.Word = {
    run: async (fn) => fn(wordContext),
    InsertLocation: { replace: 'Replace', after: 'After', before: 'Before' },
  };
  window.PowerPoint = {
    run: async (fn) => fn(pptContext),
  };
})();
