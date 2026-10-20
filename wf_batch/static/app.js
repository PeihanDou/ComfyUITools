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
document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
        document.querySelectorAll('.tab-content').forEach(s => s.classList.remove('active'));
        btn.classList.add('active');
        el(`tab-${btn.dataset.tab}`).classList.add('active');
    });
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
    // 重新填充所有分组中的节点选择框
    if (!data) return;
    const map = getAllEditableParams();
    document.querySelectorAll('.override-node-select').forEach(sel => {
        sel.innerHTML = '';
        Object.keys(map).forEach(nid => {
            const opt = document.createElement('option');
            opt.value = nid;
            opt.textContent = `#${nid} ${findNodeTitle(nid)}`;
            sel.appendChild(opt);
        });
    });
}

function findNodeTitle(nodeId) {
    if (!currentWorkflowInfo) return '';
    const node = (currentWorkflowInfo.nodes || []).find(n => n.node_id === String(nodeId));
    return node ? node.title : '';
}

function addGroupCard() {
    groupCount++;
    const list = el('group-list');
    const map = getAllEditableParams();

    const card = document.createElement('div');
    card.className = 'group-card';
    card.dataset.gid = groupCount;

    let nodeOptions = '';
    Object.keys(map).forEach(nid => {
        nodeOptions += `<option value="${nid}">#${nid} ${escHtml(findNodeTitle(nid))}</option>`;
    });

    card.innerHTML = `
        <div class="group-label">分组 ${groupCount}</div>
        <button class="btn-remove-group" title="删除此分组">✕</button>
        <div class="row">
            <label>运行范围：</label>
            <input type="number" class="g-start" value="1" min="1">
            <span>—</span>
            <input type="number" class="g-end" value="10" min="1">
            <span class="small text-muted">（第几次到第几次，含端点）</span>
        </div>
        <div class="row">
            <label>保存文件夹：</label>
            <input type="text" class="g-folder" value="group_${groupCount}" placeholder="如 group_A 或 run1/{10.seed}">
        </div>
        <div class="row">
            <label>节点参数覆盖：</label>
            <button class="btn small btn-add-override" type="button">＋ 添加参数</button>
        </div>
        <div class="group-overrides"></div>
    `;

    // 删除分组
    card.querySelector('.btn-remove-group').addEventListener('click', () => {
        card.remove();
        renumberGroups();
    });

    // 添加参数覆盖行
    card.querySelector('.btn-add-override').addEventListener('click', () => {
        addOverrideRow(card, map, '', '');
    });

    // 默认添加两行空参数覆盖（方便直接使用）
    addOverrideRow(card, map, '', '');
    addOverrideRow(card, map, '', '');

    list.appendChild(card);
}

function addOverrideRow(card, map, presetNode, presetParam) {
    const box = card.querySelector('.group-overrides');
    if (!box) return;

    const row = document.createElement('div');
    row.className = 'override-row';

    let nodeOptions = '';
    Object.keys(map).forEach(nid => {
        const sel = nid === String(presetNode) ? 'selected' : '';
        nodeOptions += `<option value="${nid}" ${sel}>#${nid} ${escHtml(findNodeTitle(nid))}</option>`;
    });

    row.innerHTML = `
        <select class="override-node-select">
            ${nodeOptions || '<option value="">无节点</option>'}
        </select>
        <select class="override-param-select">
            <option value="">-- 参数 --</option>
        </select>
        <input type="text" class="override-value" placeholder="新值" value="${escHtml(presetParam || '')}">
        <button class="override-remove" type="button">✕</button>
    `;

    // 填充参数选择框
    const nodeSel = row.querySelector('.override-node-select');
    const paramSel = row.querySelector('.override-param-select');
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
        if (presetParam && params.includes(presetParam)) {
            paramSel.value = presetParam;
        }
    };
    nodeSel.addEventListener('change', refreshParams);
    refreshParams();

    row.querySelector('.override-remove').addEventListener('click', () => row.remove());
    box.appendChild(row);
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
        const start = parseInt(card.querySelector('.g-start').value) || 1;
        const end = parseInt(card.querySelector('.g-end').value) || 1;
        const folder = card.querySelector('.g-folder').value || '';

        // 收集该分组的参数覆盖
        const overrides = {};
        card.querySelectorAll('.override-row').forEach(row => {
            const nid = row.querySelector('.override-node-select').value;
            const param = row.querySelector('.override-param-select').value;
            const val = row.querySelector('.override-value').value;
            if (nid && param) {
                if (!overrides[nid]) overrides[nid] = {};
                // 尝试智能转换类型
                if (val === 'true') overrides[nid][param] = true;
                else if (val === 'false') overrides[nid][param] = false;
                else if (!isNaN(Number(val)) && val.trim() !== '') overrides[nid][param] = Number(val);
                else overrides[nid][param] = val;
            }
        });

        groups.push({ start, end, overrides, folder });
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
        // 切换到历史页查看
        document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
        document.querySelectorAll('.tab-content').forEach(s => s.classList.remove('active'));
        document.querySelector('.tab-btn[data-tab="history"]').classList.add('active');
        el('tab-history').classList.add('active');
        refreshHistory();
    } catch (e) {
        toast(`启动失败: ${e.message}`, 'error');
    } finally {
        el('btn-start-batch').disabled = false;
    }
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

            const totalOk = task.results.filter(r => r.ok).length;
            const totalFail = task.results.length - totalOk;

            item.innerHTML = `
                <div class="history-header">
                    <div class="history-name">${escHtml(task.name)}</div>
                    <div class="history-meta">
                        批次ID: ${task.batch_id}<br>
                        工作流: ${escHtml(task.workflow_path)}<br>
                        总运行: ${task.total_runs} 次 · 成功: ${totalOk} · 失败: ${totalFail}<br>
                        保存: <code>${escHtml(task.save_base)}</code><br>
                        创建: ${task.created_at}
                        ${task.error_message ? `<br><span style="color:var(--error)">错误: ${escHtml(task.error_message)}</span>` : ''}
                    </div>
                    <div class="history-groups">
                        ${task.groups.map(g =>
                            `<span class="history-group-item">${g.start}-${g.end} 次 → ${escHtml(g.folder)}</span>`
                        ).join('')}
                    </div>
                </div>
                <div>
                    <span class="task-status ${task.status}">${statusText(task.status)}</span>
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
    el('btn-add-group').addEventListener('click', addGroupCard);
    el('btn-start-batch').addEventListener('click', startBatch);
    el('btn-refresh-history').addEventListener('click', refreshHistory);

    installImportHandler();

    // 初始加载
    checkHealth();
    refreshWorkflows();
    setInterval(checkHealth, 10000);
    setInterval(() => {
        // 如果在历史页，自动刷新
        if (el('tab-history').classList.contains('active')) {
            refreshHistory();
        }
    }, 3000);
});