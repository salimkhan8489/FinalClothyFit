(() => {
  const root = document.getElementById('sizeChartEditor');
  if (!root) return;
  const configs = JSON.parse(root.dataset.chartConfig || '{}');
  const initial = root.dataset.initialChart ? JSON.parse(root.dataset.initialChart) : null;
  const typeSelect = document.getElementById('sizeChartType');
  const head = document.getElementById('sizeChartHead');
  const body = document.getElementById('sizeChartBody');
  const hidden = document.getElementById('sizeChartJson');
  const categorySelect = document.querySelector('select[name="category"]');
  const sizes = ['S', 'M', 'L', 'XL', 'XXL'];
  let currentChart = initial && initial.rows ? initial : null;
  let manuallySelected = Boolean(initial);

  function inferType(category) {
    const value = String(category || '').toLowerCase();
    if (/(pant|trouser|jean|track|jogger|short)/.test(value)) return 'bottoms';
    if (/(hoodie|sweatshirt|sweater)/.test(value)) return 'hoodie';
    return 'tops';
  }
  function makeDefault(type) {
    const config = configs[type] || configs.tops;
    const rows = {};
    sizes.forEach(size => {
      rows[size] = {};
      config.fields.forEach((field, index) => rows[size][field[0]] = config.defaults[size][index]);
    });
    return { type, unit: 'cm', measurements: config.fields.map(x => x[0]), rows };
  }
  function getCurrent() {
    const type = typeSelect.value;
    const config = configs[type] || configs.tops;
    const rows = {};
    sizes.forEach(size => {
      rows[size] = {};
      config.fields.forEach(([key]) => {
        const input = body.querySelector(`[data-size="${size}"][data-field="${key}"]`);
        const raw = input ? input.value.trim() : '';
        rows[size][key] = raw === '' ? null : Number(raw);
      });
    });
    return { type, unit: 'cm', measurements: config.fields.map(x => x[0]), rows };
  }
  function render(chart) {
    const config = configs[chart.type] || configs.tops;
    typeSelect.value = chart.type;
    head.innerHTML = `<tr><th>Size</th>${config.fields.map(f => `<th>${f[1]} (cm)</th>`).join('')}</tr>`;
    body.innerHTML = '';
    sizes.forEach(size => {
      const row = document.createElement('tr');
      row.innerHTML = `<th scope="row">${size}</th>`;
      config.fields.forEach(([key, label]) => {
        const cell = document.createElement('td');
        const input = document.createElement('input');
        input.type = 'number'; input.min = '0'; input.max = '500'; input.step = '0.1';
        input.inputMode = 'decimal'; input.setAttribute('aria-label', `${size} ${label} in centimetres`);
        input.dataset.size = size; input.dataset.field = key;
        const value = chart.rows?.[size]?.[key];
        input.value = value === null || value === undefined ? '' : value;
        input.placeholder = '—';
        input.addEventListener('input', syncHidden);
        cell.appendChild(input); row.appendChild(cell);
      });
      body.appendChild(row);
    });
    syncHidden();
  }
  function syncHidden() { hidden.value = JSON.stringify(getCurrent()); }
  function renderSelectedProductImages() {
    const target = document.getElementById('sizeChartImageReferences');
    if (!target) return;
    const files = [...document.querySelectorAll('.variant-images')].flatMap(input => [...(input.files || [])]);
    if (!files.length) return;
    target.innerHTML = '';
    files.slice(0, 8).forEach(file => {
      const image = document.createElement('img');
      image.alt = `Selected product image: ${file.name}`;
      const url = URL.createObjectURL(file); image.src = url;
      image.onload = () => URL.revokeObjectURL(url);
      target.appendChild(image);
    });
  }
  typeSelect.addEventListener('change', () => render(makeDefault(typeSelect.value)));
  document.querySelectorAll('.variant-images').forEach(input => input.addEventListener('change', renderSelectedProductImages));
  document.addEventListener('change', event => {
    if (event.target.matches('.variant-images')) renderSelectedProductImages();
  });
  if (categorySelect && !currentChart) {
    const inferred = inferType(categorySelect.value);
    typeSelect.value = inferred;
    currentChart = makeDefault(inferred);
    categorySelect.addEventListener('change', () => {
      if (!manuallySelected) render(makeDefault(inferType(categorySelect.value)));
    });
    typeSelect.addEventListener('change', () => { manuallySelected = true; });
  }
  if (!currentChart) currentChart = makeDefault(typeSelect.value || 'tops');
  render(currentChart);
  const form = root.closest('form');
  if (form) form.addEventListener('submit', () => { syncHidden(); });
})();
