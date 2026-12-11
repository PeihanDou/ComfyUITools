/* ==========================================================
 * ComfyUI 批量任务管理 前端逻辑
 * ========================================================== */

// ====== 全局状态 ======
let currentWorkflowInfo = null;   // 最近一次加载/解析的工作流信息
let groupCount = 0;               // 分组计数器

// ====== DOM 辅助 ======
function el(id) { return document.getElementById(id); }

function toast(msg, type = 'info') {
    let t = el('toast');
    t.textContent = msg;
    t.className = `toast show ${type}`;
    setTimeout(() => { t.className = 'toast'; }, 3500);
}

async function api(method, url, body) {
    const opts = { method, headers: { 'Content-Type': 'application/json' } };
    if (body !== undefined) opts.body = JSON.stringify(body);
    const resp = await fetch(url, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
        throw new Error(data.detail || JSON.stringify(data) || `HTTP ${resp.status}`);
    }
    return data;
}

// ====== Tab 切换 ======
function switchTab(name) {
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
    document.querySelectorAll('.tab-content').forEach(s => s.classList.toggle('active', s.id === `tab-${name}`));
}

document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
});

// ====== 健康检查 ======
async function checkHealth() {
    try {
        const data = await api('GET', '/api/health');
        const badge = el('comfyui-status');
        if (data.comfyui === 'online') {
            badge.textContent = '🟢 ComfyUI 在线';
            badge.className = 'status-badge online';
        } else {
            badge.textContent = '🔴 ComfyUI 离线';
            badge.className = 'status-badge offline';
        }
    } catch (e) {
        el('comfyui-status').textContent = '❌ 后端异常';
        el('comfyui-status').className = 'status-badge offline';
    }
}

// ====== 工作流列表 ======
async function refreshWorkflows() {
    try {
        const data = await api('GET', '/api/workflows');
        const sel = el('workflow-select');
        sel.innerHTML = '<option value="">-- 请选择工作流 JSON --</option>';
        (data.workflows || []).forEach(wf => {
            const opt = document.createElement('option');
            opt.value = wf.name;
            opt.textContent = `${wf.name} (${(wf.size/1024).toFixed(1)} KB)`;
            sel.appendChild(opt);
        });
    } catch (e) {
        toast(`刷新工作流失败: ${e.message}`, 'error');
    }
}

// ====== 加载工作流 ======
async function loadWorkflow() {
    const wfName = el('workflow-select').value;
    if (!wfName) { toast('请先选择工作流文件', 'info'); return; }
    try {
        const data = await api('POST', '/api/workflow/load', { path: wfName });
        currentWorkflowInfo = data;
        renderWorkflowStructure(data);
        renderParamEditor(data);
        populateGroupOverrides(data);
        el('batch-current-wf').textContent = `${data.filename} (${data.path})`;
        toast(`工作流加载成功：${data.filename}`, 'success');
        el('wf-meta').style.display = 'block';
    } catch (e) {
        toast(`加载失败: ${e.message}`, 'error');
    }
}

// ====== 导入工作流 ======
function installImportHandler() {
    el('btn-import-wf').addEventListener('click', () => el('file-input').click());
    el('file-input').addEventListener('change', async (ev) => {
        const file = ev.target.files[0];
        if (!file) return;
        const text = await file.text();
        try {
            const data = await api('POST', '/api/workflow/import', {
                content: text,
                filename: file.name,
            });
            currentWorkflowInfo = data;
            renderWorkflowStructure(data);
            renderParamEditor(data);
            populateGroupOverrides(data);
            el('batch-current-wf').textContent = `${data.filename} (${data.path})`;
            toast(`导入成功：${data.filename}`, 'success');
            el('wf-meta').style.display = 'block';
            refreshWorkflows();
        } catch (e) {
            toast(`导入失败: ${e.message}`, 'error');
        }
        ev.target.value = '';
    });
}

// ====== 渲染工作流结构（节点与连线） ======
function renderWorkflowStructure(data) {
    const container = el('node-flow');
    container.innerHTML = '';

    el('wf-meta').innerHTML = `
        <b>${data.filename}</b> · 共 <b>${data.node_count}</b> 个节点<br>
        路径: <code>${data.path}</code>
    `;

    (data.nodes || []).forEach(node => {
        const card = document.createElement('div');
        card.className = `node-card ${node.is_save_node ? 'save-node' : ''}`;

        const incCount = node.connections?.incoming?.length || 0;
        const outCount = node.connections?.outgoing?.length || 0;

        // header
        const header = document.createElement('div');
        header.className = 'node-header';
        header.innerHTML = `
            <div class="node-title">
                <span class="node-id-badge">#${node.node_id}</span>
                ${escHtml(node.title)}
                <span class="node-class">${escHtml(node.class_type)}</span>
                <span class="node-count-badge">可编辑 ${node.editable_count}</span>
            </div>
            <span class="chevron">▶</span>
        `;
        header.addEventListener('click', () => card.classList.toggle('expanded'));

        // body
        const body = document.createElement('div');
        body.className = 'node-body';

        // 连线信息
        const connIn = node.connections?.incoming || [];
        const connOut = node.connections?.outgoing || [];
        if (connIn.length || connOut.length) {
            let connHtml = '<div class="conn-section">';
            if (connIn.length) {
                connHtml += '<div class="conn-title">⬅ 输入连线：</div>';
                connIn.forEach(c => {
                    connHtml += `<span class="conn-item">${escHtml(c.from_node)} <span class="conn-arrow">→</span> <b>${escHtml(c.param)}</b> (输出${c.output_index})</span>`;
                });
            }
            if (connOut.length) {
                connHtml += '<div class="conn-title" style="margin-top:6px">➡ 输出连线：</div>';
                connOut.forEach(c => {
                    connHtml += `<span class="conn-item">输出${c.output_index} <span class="conn-arrow">→</span> 节点 <b>${escHtml(c.to_node)}</b> 的 ${escHtml(c.to_param)}</span>`;
                });
            }
            connHtml += '</div>';
            body.innerHTML += connHtml;
        }

        // 参数表格
        let tableHtml = `
            <table class="param-table">
                <tr><th>参数名</th><th>类型</th><th>值</th><th>状态</th></tr>
        `;
        (node.inputs || []).forEach(inp => {
            const typeTag = inp.is_connection
                ? '<span class="type-tag connection">连线</span>'
                : `<span class="type-tag ${inp.type}">${inp.type}</span>`;

            let valueCell;
            if (inp.is_connection) {
                valueCell = `<span class="param-conn-value">节点 ${escHtml(inp.from_node)} > (输出${inp.output_index})</span>`;
            } else {
                const v = inp.value;
                if (v === null) valueCell = '<em>null</em>';
                else if (typeof v === 'string') valueCell = `"${escHtml(v)}"`;
                else if (typeof v === 'boolean') valueCell = v ? 'true' : 'false';
                else valueCell = String(v);
            }
            const status = inp.editable ? '可修改' : (inp.is_connection ? '连线引用' : '只读');

            tableHtml += `
                <tr>
                    <td><b>${escHtml(inp.name)}</b></td>
                    <td>${typeTag}</td>
                    <td class="${inp.is_connection ? 'param-conn-value' : 'param-editable-value'}">${valueCell}</td>
                    <td>${status}</td>
                </tr>
            `;
        });
        tableHtml += '</table>';
        body.innerHTML += tableHtml;

        card.appendChild(header);
        card.appendChild(body);
        container.appendChild(card);
    });
}

// 转义 HTML，防止 XSS
function escHtml(s) {
    if (s === null || s === undefined) return '';
    return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
        .replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#039;');
}
// ====== 渲染参数编辑器（Tab ②） ======
function renderParamEditor(data) {
    const container = el('param-editor');
    container.innerHTML = '';

    (data.nodes || []).forEach(node => {
        const editable = (node.inputs || []).filter(i => i.editable);
        if (!editable.length) return;

        const wrapper = document.createElement('div');
        wrapper.className = 'node-card';
        wrapper.style.marginBottom = '10px';

        const header = document.createElement('div');
        header.className = 'node-header';
        header.innerHTML = `
            <div class="node-title">
                <span class="node-id-badge">#${node.node_id}</span>
                ${escHtml(node.title)}
                <span class="node-class">${escHtml(node.class_type)}</span>
            </div>
            <span class="chevron">▶</span>
        `;
        header.addEventListener('click', () => wrapper.classList.toggle('expanded'));

        const body = document.createElement('div');
        body.className = 'node-body';
        body.style.display = 'block';  // 参数页默认展开

        let tableHtml = `
            <table class="param-table">
                <tr><th>参数名</th><th>类型</th><th>当前值</th><th>新值</th></tr>
        `;
        editable.forEach(inp => {
            let inputHtml;
            if (inp.type === 'boolean') {
                inputHtml = `<input type="checkbox" data-node="${node.node_id}" data-param="${escHtml(inp.name)}" ${inp.value ? 'checked' : ''}>`;
            } else if (inp.type === 'int' || inp.type === 'float') {
                inputHtml = `<input type="number" data-node="${node.node_id}" data-param="${escHtml(inp.name)}" value="${escHtml(inp.value)}" step="any">`;
            } else {
                inputHtml = `<input type="text" data-node="${node.node_id}" data-param="${escHtml(inp.name)}" value="${escHtml(inp.value)}">`;
            }
            tableHtml += `
                <tr>
                    <td><b>${escHtml(inp.name)}</b></td>
                    <td><span class="type-tag ${inp.type}">${inp.type}</span></td>
                    <td class="param-editable-value">${escHtml(String(inp.value ?? ''))}</td>
                    <td>${inputHtml}</td>
                </tr>
            `;
        });
        tableHtml += '</table>';
        body.innerHTML = tableHtml;

        wrapper.appendChild(header);
        wrapper.appendChild(body);
        container.appendChild(wrapper);
    });
}

// ====== 收集参数编辑器中的覆盖值 ======
function collectParamOverrides() {
    const overrides = {};
    document.querySelectorAll('#param-editor input[data-node]').forEach(inp => {
        const nodeId = inp.dataset.node;
        const param = inp.dataset.param;
        if (!overrides[nodeId]) overrides[nodeId] = {};
        if (inp.type === 'checkbox') {
            overrides[nodeId][param] = inp.checked;
        } else if (inp.type === 'number') {
            const v = parseFloat(inp.value);
            overrides[nodeId][param] = isNaN(v) ? inp.value : v;
        } else {
            overrides[nodeId][param] = inp.value;
        }
    });
    return overrides;
}

// ====== 参数设置 → 直接复制为新分组 ======
// 只收集"新值"与原始值不同的参数，避免把整张参数表都塞进分组
function collectChangedParamOverrides() {
    const original = new Map();
    (currentWorkflowInfo?.nodes || []).forEach(node => {
        (node.inputs || []).forEach(inp => {
            if (inp.editable) original.set(`${node.node_id}::${inp.name}`, inp.value);
        });
    });

    const overrides = {};
    document.querySelectorAll('#param-editor input[data-node]').forEach(inp => {
        const nodeId = inp.dataset.node;
        const param = inp.dataset.param;
        let value;
        if (inp.type === 'checkbox') {
            value = inp.checked;
        } else if (inp.type === 'number') {
            const v = parseFloat(inp.value);
            value = isNaN(v) ? inp.value : v;
        } else {
            value = inp.value;
        }
        if (!isParamChanged(original.get(`${nodeId}::${param}`), value)) return;
        if (!overrides[nodeId]) overrides[nodeId] = {};
        overrides[nodeId][param] = value;
    });
    return overrides;
}

function isParamChanged(original, current) {
    if (typeof original === 'number' || typeof current === 'number') {
        return Number(original) !== Number(current);
    }
    if (typeof original === 'boolean' || typeof current === 'boolean') {
        return Boolean(original) !== Boolean(current);
    }
    return String(original ?? '') !== String(current ?? '');
}

function addGroupFromParams() {
    if (!currentWorkflowInfo) {
        toast('请先在"① 工作流"标签页加载工作流', 'error');
        return;
    }
    const overrides = collectChangedParamOverrides();
    if (!Object.keys(overrides).length) {
        toast('没有检测到已修改的参数（新值需与当前值不同）', 'info');
        return;
    }

    // 新分组接在最后一个分组之后，范围长度与上一组保持一致
    const cards = Array.from(document.querySelectorAll('.group-card'));
    let start = 1;
    let end = 10;
    if (cards.length) {
        const last = readGroupCard(cards[cards.length - 1]);
        const count = Math.max(last.end - last.start + 1, 1);
        start = last.end + 1;
        end = last.end + count;
    }

    const card = addGroupCard({
        start,
        end,
        folder: `group_${cards.length + 1}_params`,
        overrides,
    });
    renumberGroups();
    switchTab('batch');
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    const paramCount = Object.values(overrides).reduce((n, p) => n + Object.keys(p).length, 0);
    toast(`已新建分组：范围 ${start}-${end}，复制了 ${paramCount} 个修改过的参数`, 'success');
}

// ====== 分组配置管理 ======
// 收集所有可编辑参数（节点ID -> 参数名列表），用于分组配置的选择框
function getAllEditableParams() {
    const map = {};
    if (!currentWorkflowInfo) return map;
    (currentWorkflowInfo.nodes || []).forEach(node => {
        const editable = (node.inputs || []).filter(i => i.editable);
        if (editable.length) {
            map[node.node_id] = editable.map(i => i.name);
        }
    });
    return map;
}

function populateGroupOverrides(data) {
    // 重新填充所有分组中的节点/参数选择框（保留已选值）
    if (!data) return;
    const map = getAllEditableParams();
    document.querySelectorAll('.override-row').forEach(row => {
        const sel = row.querySelector('.override-node-select');
        const paramSel = row.querySelector('.override-param-select');
        if (!sel || !paramSel) return;

        const current = sel.value;
        const currentParam = paramSel.value;

        sel.innerHTML = '';
        Object.keys(map).forEach(nid => {
            const opt = document.createElement('option');
            opt.value = nid;
            opt.textContent = `#${nid} ${findNodeTitle(nid)}`;
            sel.appendChild(opt);
        });
        if (current && map[current]) sel.value = current;

        const params = map[sel.value] || [];
        paramSel.innerHTML = '<option value="">-- 参数 --</option>';
        params.forEach(p => {
            const opt = document.createElement('option');
            opt.value = p;
            opt.textContent = p;
            paramSel.appendChild(opt);
        });
        if (currentParam && params.includes(currentParam)) paramSel.value = currentParam;
    });
}

function findNodeTitle(nodeId) {
    if (!currentWorkflowInfo) return '';
    const node = (currentWorkflowInfo.nodes || []).find(n => n.node_id === String(nodeId));
    return node ? node.title : '';
}

function addGroupCard(preset = null) {
    groupCount++;
    const list = el('group-list');
    const map = getAllEditableParams();
    const gid = groupCount;

    const card = document.createElement('div');
    card.className = 'group-card';
    card.dataset.gid = gid;

    card.innerHTML = `
        <div class="group-label">分组 ${gid}</div>
        <div class="group-actions">
            <button class="btn small btn-clone-group" type="button" title="复制本组全部参数配置并新增一个分组">⧉ 复制分组</button>
            <button class="btn small btn-remove-group" type="button" title="删除此分组">✕ 删除</button>
        </div>
        <div class="row">
            <label>运行范围：</label>
            <input type="number" class="g-start" min="1">
            <span>—</span>
            <input type="number" class="g-end" min="1">
            <span class="small text-muted">（第几次到第几次，含端点）</span>
        </div>
        <div class="row">
            <label>保存文件夹：</label>
            <input type="text" class="g-folder" placeholder="如 group_A">
        </div>
        <div class="row">
            <label>节点参数覆盖：</label>
            <button class="btn small btn-add-override" type="button">＋ 添加参数</button>
        </div>
        <div class="group-overrides"></div>
    `;

    // 运行范围 / 保存文件夹（预设值用于"复制分组"）
    const initial = preset || {};
    card.querySelector('.g-start').value = initial.start ?? 1;
    card.querySelector('.g-end').value = initial.end ?? 10;
    card.querySelector('.g-folder').value = initial.folder ?? `group_${gid}`;

    // 删除分组
    card.querySelector('.btn-remove-group').addEventListener('click', () => {
        card.remove();
        renumberGroups();
    });

    // 复制分组：整套复制本组参数配置后新增一组
    card.querySelector('.btn-clone-group').addEventListener('click', () => cloneGroupCard(card));

    // 添加参数覆盖行（每次点击都取最新的工作流参数表）
    card.querySelector('.btn-add-override').addEventListener('click', () => {
        addOverrideRow(card, getAllEditableParams());
    });

    // 填充参数覆盖行；没有预设时给两行空行方便直接使用
    const presetOverrides = initial.overrides || {};
    const pairs = [];
    Object.keys(presetOverrides).forEach(nid => {
        const params = presetOverrides[nid] || {};
        Object.keys(params).forEach(p => pairs.push([nid, p, params[p]]));
    });
    if (pairs.length) {
        pairs.forEach(([nid, p, v]) => addOverrideRow(card, map, nid, p, v));
    } else {
        addOverrideRow(card, map);
        addOverrideRow(card, map);
    }

    list.appendChild(card);
    return card;
}

// ====== 分组配置读取 / 复制 ======

function readGroupCard(card) {
    const start = parseInt(card.querySelector('.g-start').value, 10) || 1;
    const endInput = parseInt(card.querySelector('.g-end').value, 10);
    return {
        start,
        end: Math.max(endInput || start, start),
        folder: (card.querySelector('.g-folder').value || '').trim(),
        overrides: collectCardOverrides(card),
    };
}

function collectCardOverrides(card) {
    const overrides = {};
    card.querySelectorAll('.override-row').forEach(row => {
        const nid = row.querySelector('.override-node-select').value;
        const param = row.querySelector('.override-param-select').value;
        if (!nid || !param) return;
        if (!overrides[nid]) overrides[nid] = {};
        overrides[nid][param] = coerceValue(row.querySelector('.override-value').value);
    });
    return overrides;
}

// 按参数类型智能转换输入框文本
function coerceValue(raw) {
    const val = (raw === null || raw === undefined) ? '' : String(raw).trim();
    if (val === 'true') return true;
    if (val === 'false') return false;
    if (val === 'null') return null;
    if (val !== '' && !isNaN(Number(val))) return Number(val);
    return val;
}

function valueToText(value) {
    if (value === null || value === undefined) return '';
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    return String(value);
}

// 复制分组：参数配置整套复制，运行范围自动接续，避免与源分组重叠
function cloneGroupCard(srcCard) {
    const cfg = readGroupCard(srcCard);
    const count = Math.max(cfg.end - cfg.start + 1, 1);
    const preset = {
        start: cfg.end + 1,
        end: cfg.end + count,
        folder: nextCopyFolderName(cfg.folder || 'group'),
        overrides: JSON.parse(JSON.stringify(cfg.overrides)),
    };
    const card = addGroupCard(preset);
    renumberGroups();
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    const label = card.querySelector('.group-label').textContent;
    toast(`已复制为${label}：范围 ${preset.start}-${preset.end}，保存到 ${preset.folder}`, 'success');
}

// 复制出的分组自动加 _copy 后缀，避免图片写进同一个目录
function nextCopyFolderName(base) {
    const used = new Set(
        Array.from(document.querySelectorAll('.g-folder')).map(i => (i.value || '').trim())
    );
    let name = `${base}_copy`;
    let n = 2;
    while (used.has(name)) { name = `${base}_copy${n}`; n++; }
    return name;
}


function addOverrideRow(card, map, presetNode = '', presetParam = '', presetValue = '') {
    const box = card.querySelector('.group-overrides');
    if (!box) return null;

    const row = document.createElement('div');
    row.className = 'override-row';

    let nodeOptions = '';
    Object.keys(map).forEach(nid => {
        const sel = String(nid) === String(presetNode) ? 'selected' : '';
        nodeOptions += `<option value="${nid}" ${sel}>#${nid} ${escHtml(findNodeTitle(nid))}</option>`;
    });

    row.innerHTML = `
        <select class="override-node-select">
            ${nodeOptions || '<option value="">无节点</option>'}
        </select>
        <select class="override-param-select">
            <option value="">-- 参数 --</option>
        </select>
        <input type="text" class="override-value" placeholder="新值">
        <button class="override-remove" type="button" title="删除该参数">✕</button>
    `;

    const nodeSel = row.querySelector('.override-node-select');
    const paramSel = row.querySelector('.override-param-select');
    row.querySelector('.override-value').value = valueToText(presetValue);

    let initialised = false;
    const refreshParams = () => {
        const nid = nodeSel.value;
        const params = map[nid] || [];
        paramSel.innerHTML = '<option value="">-- 参数 --</option>';
        params.forEach(p => {
            const opt = document.createElement('option');
            opt.value = p;
            opt.textContent = p;
            paramSel.appendChild(opt);
        });
        // 只在首次渲染时应用预设参数，之后跟随节点选择联动
        if (!initialised && presetParam && params.includes(presetParam)) {
            paramSel.value = presetParam;
        }
        initialised = true;
    };
    nodeSel.addEventListener('change', refreshParams);
    refreshParams();

    row.querySelector('.override-remove').addEventListener('click', () => row.remove());
    box.appendChild(row);
    return row;
}

function renumberGroups() {
    const cards = document.querySelectorAll('.group-card');
    cards.forEach((card, idx) => {
        card.querySelector('.group-label').textContent = `分组 ${idx + 1}`;
    });
    groupCount = cards.length;
}
// ====== 收集分组配置 ======
function collectGroups() {
    const groups = [];
    document.querySelectorAll('.group-card').forEach(card => {
        const cfg = readGroupCard(card);
        groups.push({
            start: cfg.start,
            end: cfg.end,
            overrides: cfg.overrides,
            folder: cfg.folder,
        });
    });
    return groups;
}

// ====== 启动批量任务 ======
async function startBatch() {
    if (!currentWorkflowInfo) {
        toast('请先在工作流标签页加载工作流', 'error');
        return;
    }

    const name = el('batch-name').value.trim();
    if (!name) {
        toast('请输入任务名称', 'error');
        return;
    }

    const groups = collectGroups();
    if (!groups.length) {
        toast('请至少添加一组运行配置', 'error');
        return;
    }

    // 校验范围不重叠
    const ranges = groups.map(g => [g.start, g.end]);
    ranges.sort((a, b) => a[0] - b[0]);
    for (let i = 1; i < ranges.length; i++) {
        if (ranges[i][0] <= ranges[i-1][1]) {
            toast(`警告：第 ${i} 组与第 ${i+1} 组范围重叠，请检查`, 'info');
        }
    }

    const payload = {
        name: name,
        workflow_path: currentWorkflowInfo.path,
        groups: groups,
        save_base: el('batch-save-base').value || './batch_output',
        comfyui_host: el('batch-comfyui-host').value || '127.0.0.1:8188',
    };

    el('btn-start-batch').disabled = true;
    try {
        const result = await api('POST', '/api/batch/create', payload);
        toast(`批量任务已启动！批次ID: ${result.batch_id}，共 ${result.total_runs} 次`, 'success');
        // 启动进度轮询，并切换到历史页查看
        startProgressPolling(result.batch_id);
        switchTab('history');
        refreshHistory();
    } catch (e) {
        toast(`启动失败: ${e.message}`, 'error');
    } finally {
        el('btn-start-batch').disabled = false;
    }
}

// ====== 任务进度（进度条） ======
let activeBatchId = null;
let progressTimer = null;

// 把秒数格式化成 00:00 / 1:02:03
function fmtDuration(seconds) {
    if (seconds === null || seconds === undefined || isNaN(seconds)) return '--';
    const total = Math.max(0, Math.round(Number(seconds)));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = n => String(n).padStart(2, '0');
    return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

// 生成进度条 HTML（批量任务页和历史记录共用）
function progressHtml(task) {
    const p = task.progress || {};
    const total = p.total ?? task.total_runs ?? 0;
    const completed = p.completed ?? 0;
    const failed = p.failed ?? 0;
    let percent = Number(p.percent ?? (total ? completed / total * 100 : 0));
    if (!isFinite(percent)) percent = 0;
    percent = Math.min(100, Math.max(0, percent));

    const status = task.status || 'pending';
    const groupNo = Number(p.current_group ?? task.current_group ?? 0) + 1;
    const runNo = p.current_run ?? task.current_run ?? 0;

    const info = [
        `<span class="progress-count">${completed}/${total}</span>`,
        `<span class="progress-percent">${percent.toFixed(1)}%</span>`,
    ];
    if (status === 'running') {
        info.push(`当前：第 ${groupNo} 组 · 第 ${runNo} 次`);
        if (p.current_run_elapsed !== null && p.current_run_elapsed !== undefined) {
            info.push(`本次 ${fmtDuration(p.current_run_elapsed)}`);
        }
    }
    info.push(`已用时 ${fmtDuration(p.elapsed_seconds)}`);
    if (status === 'running' && p.eta_seconds !== null && p.eta_seconds !== undefined) {
        info.push(`预计剩余 ${fmtDuration(p.eta_seconds)}`);
    }
    if (failed > 0) info.push(`<span class="progress-failed">失败 ${failed}</span>`);

    // 单次出图可能很久，总进度不动时用流动条表示"正在执行"
    const runningBar = status === 'running'
        ? '<div class="run-inprogress"><div class="indeterminate"></div></div>'
        : '';

    return `
        <div class="progress-track">
            <div class="progress-fill ${status}" style="width:${percent.toFixed(1)}%"></div>
        </div>
        ${runningBar}
        <div class="progress-info">${info.join(' · ')}</div>
    `;
}

function renderProgressPanel(task) {
    const panel = el('run-progress-panel');
    const body = el('run-progress-body');
    if (!panel || !body) return;
    panel.style.display = 'block';

    const cancelHtml = task.status === 'running'
        ? '<button class="btn small danger" id="btn-cancel-batch" type="button">⏹ 取消任务</button>'
        : '';
    body.innerHTML = `
        <div class="progress-head">
            <div>
                <b>${escHtml(task.name)}</b>
                <span class="text-muted small">批次 ${escHtml(task.batch_id)} · ${statusText(task.status)}</span>
            </div>
            ${cancelHtml}
        </div>
        ${progressHtml(task)}
    `;
    const btn = el('btn-cancel-batch');
    if (btn) btn.addEventListener('click', () => cancelBatch(task.batch_id));
}

async function cancelBatch(batchId) {
    try {
        await api('POST', `/api/batch/${batchId}/cancel`);
        toast('已请求取消任务', 'info');
        pollProgress();
        refreshHistory();
    } catch (e) {
        toast(`取消失败: ${e.message}`, 'error');
    }
}

async function pollProgress() {
    if (!activeBatchId) return;
    try {
        const task = await api('GET', `/api/batch/${activeBatchId}`);
        renderProgressPanel(task);
        if (task.status !== 'running' && task.status !== 'pending') {
            stopProgressPolling();
            if (task.status === 'finished') {
                toast(`任务完成：${task.name}（共 ${task.total_runs} 次）`, 'success');
            } else if (task.status === 'error') {
                toast(`任务出错：${task.error_message || '详见历史记录'}`, 'error');
            } else if (task.status === 'cancelled') {
                toast('任务已取消', 'info');
            }
            refreshHistory();
        }
    } catch (e) {
        stopProgressPolling();
    }
}

function startProgressPolling(batchId) {
    activeBatchId = batchId;
    const panel = el('run-progress-panel');
    if (panel) panel.style.display = 'block';
    if (progressTimer) clearInterval(progressTimer);
    progressTimer = setInterval(pollProgress, 1000);
    pollProgress();
}

function stopProgressPolling() {
    if (progressTimer) {
        clearInterval(progressTimer);
        progressTimer = null;
    }
}

// 页面刷新后接续显示正在运行的任务
async function attachRunningBatch() {
    try {
        const data = await api('GET', '/api/batches');
        const tasks = data.tasks || [];
        const running = tasks.find(t => t.status === 'running' || t.status === 'pending');
        if (running) {
            startProgressPolling(running.batch_id);
        } else if (tasks.length) {
            renderProgressPanel(tasks[0]);
        }
    } catch (e) { /* 忽略 */ }
}

// ====== 刷新历史 ======
async function refreshHistory() {
    const listEl = el('history-list');
    try {
        const data = await api('GET', '/api/batches');
        const tasks = data.tasks || [];

        if (!tasks.length) {
            listEl.innerHTML = '<div class="placeholder-text">暂无任务记录。</div>';
            return;
        }

        listEl.innerHTML = '';
        tasks.forEach(task => {
            const item = document.createElement('div');
            item.className = 'history-item';

            const results = task.results || [];
            const okCount = results.filter(r => r.ok).length;
            const failCount = results.length - okCount;
            const cancelBtn = task.status === 'running'
                ? `<button class="btn small danger btn-cancel-task" data-id="${task.batch_id}" type="button">取消</button>`
                : '';
            const timeLine = [
                `创建: ${task.created_at}`,
                task.started_at ? `开始: ${task.started_at}` : '',
                task.finished_at ? `结束: ${task.finished_at}` : '',
            ].filter(Boolean).join(' · ');

            item.innerHTML = `
                <div class="history-header">
                    <div class="history-name">${escHtml(task.name)}</div>
                    <div class="history-meta">
                        批次ID: ${task.batch_id} · 工作流: ${escHtml(task.workflow_path)}<br>
                        总运行: ${task.total_runs} 次 · 成功: ${okCount} · 失败: ${failCount}<br>
                        保存: <code>${escHtml(task.save_base)}</code><br>
                        ${timeLine}
                        ${task.error_message ? `<br><span style="color:var(--error)">错误: ${escHtml(task.error_message)}</span>` : ''}
                    </div>
                    <div class="history-progress">${progressHtml(task)}</div>
                    <div class="history-groups">
                        ${task.groups.map(g =>
                            `<span class="history-group-item">${g.start}-${g.end} 次 → ${escHtml(g.folder)}</span>`
                        ).join('')}
                    </div>
                </div>
                <div class="history-right">
                    <span class="task-status ${task.status}">${statusText(task.status)}</span>
                    ${cancelBtn}
                </div>
            `;

            listEl.appendChild(item);
        });
    } catch (e) {
        listEl.innerHTML = `<div class="placeholder-text">刷新失败: ${e.message}</div>`;
    }
}

function statusText(s) {
    const map = {
        pending: '待执行', running: '执行中', finished: '已完成',
        error: '出错', cancelled: '已取消',
    };
    return map[s] || s;
}

// ====== 初始化 ======
document.addEventListener('DOMContentLoaded', () => {
    // 事件绑定
    el('btn-refresh-wf').addEventListener('click', refreshWorkflows);
    el('btn-load-wf').addEventListener('click', loadWorkflow);
    el('btn-add-group').addEventListener('click', () => addGroupCard());
    el('btn-start-batch').addEventListener('click', startBatch);
    el('btn-refresh-history').addEventListener('click', refreshHistory);
    el('btn-params-to-group').addEventListener('click', addGroupFromParams);

    // 历史记录中的"取消"按钮（事件委托，列表刷新后依然有效）
    el('history-list').addEventListener('click', ev => {
        const btn = ev.target.closest('.btn-cancel-task');
        if (btn) cancelBatch(btn.dataset.id);
    });

    installImportHandler();

    // 初始加载
    checkHealth();
    refreshWorkflows();
    attachRunningBatch();
    setInterval(checkHealth, 10000);
    setInterval(() => {
        // 如果在历史页，自动刷新（运行中进度条实时更新）
        if (el('tab-history').classList.contains('active')) {
            refreshHistory();
        }
    }, 2000);
});