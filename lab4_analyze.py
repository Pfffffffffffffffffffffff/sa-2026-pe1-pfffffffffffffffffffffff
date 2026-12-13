#!/usr/bin/env python3
"""Recalculate lab 4 from CSV; generate the report and two SVG figures.

Python 3.9+; standard library only. Run: python lab4_analyze.py
"""
import csv
import html
import math
import textwrap
from collections import deque
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
NAMES = {
    "resident": "Житель",
    "dispatcher": "Диспетчер",
    "requests": "Реестр заявок",
    "uk": "УК",
}
DETAILS = {
    "resident": "Сообщает о проблеме",
    "dispatcher": "Принимает и уточняет",
    "requests": "Хранит карточку и статус",
    "uk": "Организует исполнение",
}
NODE_COLORS = {
    "resident": ("#ecfdf5", "#059669"),
    "dispatcher": ("#eff6ff", "#2563eb"),
    "requests": ("#fff7ed", "#ea580c"),
    "uk": ("#f5f3ff", "#7c3aed"),
}
FLOW_COLORS = {"intake": "#2563eb", "processing": "#7c3aed", "response": "#db5c32"}
FLOW_NAMES = {"intake": "Приём и передача заявки", "processing": "Назначение и обновление статуса", "response": "Ответ жильцу"}
# The return path contains both processing edges and the final response edge.
ROUTES = {
    "intake": ("resident", "uk", frozenset({"intake"})),
    "response": ("uk", "resident", frozenset({"processing", "response"})),
}

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))

def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

def read_inputs(base=BASE_DIR):
    with (base / "lab4_adjacency.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or reader.fieldnames[0] != "node":
            raise ValueError("The first matrix column must be 'node'.")
        nodes = reader.fieldnames[1:]
        rows = list(reader)
    if len(nodes) != len(set(nodes)) or set(nodes) != set(NAMES):
        raise ValueError("Use the four unique node IDs: " + ", ".join(NAMES))
    if [row["node"] for row in rows] != nodes:
        raise ValueError("Matrix row labels must match column order.")
    matrix = {}
    for row in rows:
        try:
            values = {node: int(row[node]) for node in nodes}
        except (ValueError, TypeError) as error:
            raise ValueError("Matrix cells must be integers 0 or 1.") from error
        if any(value not in (0, 1) for value in values.values()):
            raise ValueError("Matrix cells must be 0 or 1.")
        if values[row["node"]]:
            raise ValueError("This model does not use self-loops.")
        matrix[row["node"]] = values

    edges = read_csv(base / "lab4_edges.csv")
    pairs = set()
    for edge in edges:
        if not all(key in edge for key in ("source", "target", "flow", "mission")):
            raise ValueError("Edge columns: source,target,flow,mission.")
        pair = (edge["source"], edge["target"])
        if any(node not in nodes for node in pair) or pair in pairs:
            raise ValueError("Unknown or duplicate edge: " + str(pair))
        if edge["mission"] not in FLOW_COLORS or not edge["flow"].strip():
            raise ValueError("Each edge needs a nonempty flow and a valid mission.")
        pairs.add(pair)
    expected = {(a, b) for a in nodes for b in nodes if matrix[a][b]}
    if pairs != expected:
        raise ValueError("Matrix and edge list differ. Update both source CSV files.")

    timing = read_csv(base / "lab4_timing_assumptions.csv")
    if len(timing) != 3 or {row["failure_node"] for row in timing} != set(nodes) - {"resident"}:
        raise ValueError("Timing assumptions must contain each internal node once.")
    for row in timing:
        detection = float(row["detect_after_min"])
        survives = float(row["survives_hours"])
        if not all(math.isfinite(x) and x >= 0 for x in (detection, survives)):
            raise ValueError("Timing assumptions must be finite and nonnegative.")
        if not detection.is_integer():
            raise ValueError("detect_after_min must be an integer.")
    return nodes, matrix, edges, timing

def calculate_degrees(nodes, matrix):
    return [
        {"node": node,
         "in_degree": sum(matrix[source][node] for source in nodes),
         "out_degree": sum(matrix[node].values()),
         "total_degree": sum(matrix[source][node] for source in nodes) + sum(matrix[node].values())}
        for node in nodes
    ]

def find_path(nodes, edges, mission, removed=None):
    source, target, allowed = ROUTES[mission]
    if source == removed or target == removed:
        return None
    adjacency = {node: [] for node in nodes if node != removed}
    for edge in edges:
        a, b = edge["source"], edge["target"]
        if a != removed and b != removed and edge["mission"] in allowed:
            adjacency[a].append(b)
    queue = deque([[source]])
    seen = {source}
    while queue:
        path = queue.popleft()
        if path[-1] == target:
            return path
        for neighbor in adjacency[path[-1]]:
            if neighbor not in seen:
                seen.add(neighbor)
                queue.append(path + [neighbor])
    return None

def analyze_failures(nodes, edges):
    baseline_ok = all(find_path(nodes, edges, mission) is not None for mission in ROUTES)
    rows = []
    for removed in [None] + [node for node in nodes if node != "resident"]:
        reachable = {name: find_path(nodes, edges, name, removed) is not None for name in ROUTES}
        operational = all(reachable.values())
        if removed is None:
            result = "Исходная система работает" if operational else "Исходная система уже нарушена"
        elif not baseline_ok:
            result = "Исходная система уже нарушена: причинный вывод об отказе не делается"
        else:
            result = "Функция сохраняется" if operational else "Критическая точка отказа"
        rows.append({
            "removed_node": removed or "none",
            "intake_path": str(reachable["intake"]).lower(),
            "response_path": str(reachable["response"]).lower(),
            "system_operational": str(operational).lower(),
            "result": result,
        })
    return rows

def calculate_timing(rows):
    results = []
    for row in rows:
        detection = int(row["detect_after_min"])
        hours = float(row["survives_hours"])
        results.append({
            "failure_node": row["failure_node"],
            "detect_after_min": detection,
            "survives_hours": hours,
            "surviving_activity": row["surviving_activity"],
            "activity_outlasts_detection_min": max(0, round(hours * 60 - detection, 6)),
            "basis": row["basis"],
        })
    return results

def esc(value):
    return html.escape(str(value), quote=True)

def text(x, y, value, size=20, color="#15233b", weight=400, anchor="start"):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}" text-anchor="{anchor}">{esc(value)}</text>'

def wrapped(x, y, value, width=28, size=18, color="#334155", anchor="middle", gap=24):
    return "".join(text(x, y + i * gap, line, size, color, anchor=anchor)
                   for i, line in enumerate(textwrap.wrap(str(value), width=width)))

def svg_start(height, title, subtitle):
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="{height}" viewBox="0 0 1500 {height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">{esc(title)}</title><desc id="desc">{esc(subtitle)}</desc>',
        '<defs>',
        '<style>text{font-family:"Segoe UI",Arial,sans-serif}</style>',
        *[f'<marker id="arrow-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0L10 5L0 10Z" fill="{color}"/></marker>'
          for name, color in FLOW_COLORS.items()],
        '</defs>',
        f'<rect width="1500" height="{height}" fill="#f3f6fc"/>',
        '<rect width="1500" height="155" fill="#15233b"/>',
        '<rect x="55" y="35" width="6" height="80" rx="3" fill="#35d3bd"/>',
        text(82, 53, "ЛАБОРАТОРНАЯ 04  /  ГРАФ СВЯЗЕЙ И МАТРИЦА", 15, "#9fe6dc", 600),
        text(82, 96, title, 31, "#ffffff", 700),
        text(82, 129, subtitle, 17, "#d4deef"),
    ]

def lane_assignments(edges, node_index):
    placements = {}
    lane_intervals = {"top": [], "bottom": []}
    # Short edges share a level; overlapping longer edges get a separate level.
    ordered = sorted(edges, key=lambda e: abs(node_index[e["source"]] - node_index[e["target"]]))
    for edge in ordered:
        a, b = node_index[edge["source"]], node_index[edge["target"]]
        side = "top" if a < b else "bottom"
        interval = (min(a, b), max(a, b))
        lanes = lane_intervals[side]
        lane = next((i for i, occupied in enumerate(lanes)
                     if all(interval[1] <= left or interval[0] >= right for left, right in occupied)), len(lanes))
        if lane == len(lanes):
            lanes.append([])
        lanes[lane].append(interval)
        placements[(edge["source"], edge["target"])] = (side, lane)
    return placements, max(1, len(lane_intervals["top"])), max(1, len(lane_intervals["bottom"]))

def render_graph(base, nodes, matrix, edges, degrees, failures):
    index = {node: i for i, node in enumerate(nodes)}
    positions = {node: 200 + i * 365 for i, node in enumerate(nodes)}
    layout, top_count, bottom_count = lane_assignments(edges, index)
    node_y, node_h = 210 + top_count * 95, 160
    footer_y = node_y + node_h + bottom_count * 95 + 100
    height = footer_y + 195
    lines = svg_start(height, "Как заявка проходит через систему",
                      "У каждой стрелки подписано содержимое потока; направления заданы в исходных CSV.")
    for edge in edges:
        a, b = edge["source"], edge["target"]
        side, lane = layout[(a, b)]
        xa, xb = positions[a], positions[b]
        if side == "top":
            sy = node_y
            sx, tx = xa + 65, xb - 65
            label_y = 210 + (top_count - 1 - lane) * 95
            cy = label_y + 24
        else:
            sy = node_y + node_h
            sx, tx = xa - 65, xb + 65
            label_y = sy + 80 + lane * 95
            cy = label_y - 27
        color = FLOW_COLORS[edge["mission"]]
        lines.append(f'<path d="M{sx} {sy} C{sx} {cy} {tx} {cy} {tx} {sy}" fill="none" stroke="{color}" stroke-width="3" marker-end="url(#arrow-{edge["mission"]})"/>')
        lines.append(wrapped((xa + xb) / 2, label_y, edge["flow"], width=28, size=18, color=color))
    by_node = {row["node"]: row for row in degrees}
    for i, node in enumerate(nodes):
        cx = positions[node]
        fill, color = NODE_COLORS[node]
        x = cx - 130
        lines.append(f'<rect x="{x}" y="{node_y}" width="260" height="{node_h}" rx="18" fill="{fill}" stroke="{color}" stroke-width="2"/>')
        lines.append(text(x + 20, node_y + 30, f"0{i+1}  /  {node}", 14, color, 600))
        lines.append(text(x + 20, node_y + 66, NAMES[node], 25, "#15233b", 700))
        lines.append(text(x + 20, node_y + 94, DETAILS[node], 17, "#475569"))
        d = by_node[node]
        lines.append(text(x + 20, node_y + 133, f'Вход {d["in_degree"]}   ·   Выход {d["out_degree"]}   ·   Всего {d["total_degree"]}', 17, color, 600))
    for i, mission in enumerate(FLOW_COLORS):
        x = 70 + i * 475
        y = footer_y - 18
        lines.append(f'<path d="M{x} {y-5} H{x+32}" stroke="{FLOW_COLORS[mission]}" stroke-width="3" marker-end="url(#arrow-{mission})"/>')
        lines.append(text(x + 45, y, FLOW_NAMES[mission], 16, "#334155"))
    lines.append(f'<rect x="55" y="{footer_y+15}" width="1390" height="125" rx="18" fill="#ffffff" stroke="#dce4ef"/>')
    critical = [NAMES[r["removed_node"]] for r in failures[1:] if r["result"] == "Критическая точка отказа"]
    works = sum(failures[0][key] == "true" for key in ("intake_path", "response_path"))
    lines.append(text(80, footer_y + 50, f"ИСХОДНЫЙ ГРАФ: {len(nodes)} ВЕРШИНЫ  ·  {len(edges)} РЁБЕР  ·  МАРШРУТОВ ДОСТУПНО {works}/2", 16, "#2563eb", 600))
    lines.append(text(80, footer_y + 88, "Критические вершины: " + (", ".join(critical) or "не выявлены при данной проверке"), 23, "#15233b", 700))
    lines.append(text(80, footer_y + 118, "Критичность определена удалением вершины и проверкой двух обязательных маршрутов.", 17, "#475569"))
    lines.append(text(60, height - 19, "Учебная модель: связи описывают обмен информацией. Реальная пропускная способность не измерена.", 15, "#64748b"))
    lines.append("</svg>")
    (base / "lab4_graph.svg").write_text("\n".join(lines) + "\n", encoding="utf-8")

def render_analysis(base, nodes, matrix, degrees):
    lines = svg_start(920, "Матрица и степени: расчёт виден целиком",
                      "Строка — отправитель, столбец — получатель. Единица означает наличие направленной связи.")
    for x, w in ((55, 670), (750, 695)):
        lines.append(f'<rect x="{x}" y="185" width="{w}" height="575" rx="18" fill="#ffffff" stroke="#dce4ef"/>')
    lines += [text(85, 230, "01  Матрица смежности A", 24, weight=700),
              text(85, 261, "Данные: lab4_adjacency.csv", 16, "#64748b")]
    aliases = {"resident": "Ж", "dispatcher": "Д", "requests": "Р", "uk": "У"}
    gx, gy, cell = 330, 340, 75
    for j, node in enumerate(nodes):
        lines.append(text(gx + j * cell + 35, gy - 30, aliases[node], 22, "#334155", 600, "middle"))
    for i, source in enumerate(nodes):
        lines.append(text(gx - 24, gy + i * cell + 46, NAMES[source], 18, "#334155", anchor="end"))
        for j, target in enumerate(nodes):
            value = matrix[source][target]
            color = "#2563eb" if value else "#edf2fa"
            lines.append(f'<rect x="{gx+j*cell}" y="{gy+i*cell}" width="69" height="69" rx="11" fill="{color}"/>')
            lines.append(text(gx + j * cell + 34, gy + i * cell + 45, value, 25, "#ffffff" if value else "#718198", 600, "middle"))
    lines += [text(85, 689, "Ж — житель · Д — диспетчер · Р — реестр · У — УК", 17, "#475569"),
              text(85, 723, "В таблице хранится направление, а не объём потока.", 17, "#64748b"),
              text(780, 230, "02  Степени вершин", 24, weight=700),
              text(780, 262, "Число входящих и исходящих связей", 16, "#64748b")]
    maximum = max(1, max(max(d["in_degree"], d["out_degree"]) for d in degrees))
    bx, scale = 1010, 300 / maximum
    for i, d in enumerate(degrees):
        y = 333 + i * 91
        lines.append(text(780, y + 22, NAMES[d["node"]], 18, "#334155", 600))
        for dy, key, color in ((0, "in_degree", "#0d9488"), (32, "out_degree", "#7c3aed")):
            width = d[key] * scale
            lines.append(f'<rect x="{bx}" y="{y+dy}" width="300" height="23" rx="6" fill="#edf2fa"/>')
            if width:
                lines.append(f'<rect x="{bx}" y="{y+dy}" width="{width}" height="23" rx="6" fill="{color}"/>')
            lines.append(text(bx + width + 10, y + dy + 18, d[key], 18, color, 600))
        lines.append(text(1360, y + 34, f'Σ {d["total_degree"]}', 19, "#15233b", 600, "middle"))
    for x, color, label in ((785, "#0d9488", "Входящая степень"), (1075, "#7c3aed", "Исходящая степень")):
        lines.append(f'<rect x="{x}" y="710" width="18" height="18" rx="4" fill="{color}"/>')
        lines.append(text(x + 30, 726, label, 17, "#475569"))
    edge_count = sum(sum(row.values()) for row in matrix.values())
    lines.append('<rect x="55" y="790" width="1390" height="95" rx="18" fill="#e7f2ef"/>')
    lines.append(text(80, 829, f"Проверка суммы: входы = {sum(d['in_degree'] for d in degrees)}; выходы = {sum(d['out_degree'] for d in degrees)}; рёбра = {edge_count}.", 23, "#115e59", 700))
    lines.append(text(80, 862, "Высокая степень показывает число связей. Точку отказа доказывает отдельный тест удаления вершины.", 18, "#235f58"))
    lines.append("</svg>")
    (base / "lab4_analysis.svg").write_text("\n".join(lines) + "\n", encoding="utf-8")

def table(headers, rows):
    return "\n".join(["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"] +
                     ["| " + " | ".join(str(cell).replace("|", "/").replace("\n", " ") for cell in row) + " |" for row in rows])

def path_label(path):
    return " → ".join(NAMES[node] for node in path) if path else "Маршрут отсутствует"

def render_report(base, nodes, matrix, edges, degrees, failures, timing):
    critical = [NAMES[r["removed_node"]] for r in failures[1:] if r["result"] == "Критическая точка отказа"]
    highest = max(d["total_degree"] for d in degrees)
    leaders = ", ".join(NAMES[d["node"]] for d in degrees if d["total_degree"] == highest)
    base_ok = failures[0]["system_operational"] == "true"
    input_path = find_path(nodes, edges, "intake")
    output_path = find_path(nodes, edges, "response")
    edge_count = len(edges)
    degree_table = table(["Вершина", "Входящая степень", "Исходящая степень", "Суммарная степень"],
                         [[NAMES[d["node"]], d["in_degree"], d["out_degree"], d["total_degree"]] for d in degrees])
    failure_table = table(["Удалённая вершина", "Приём: житель → УК", "Ответ: УК → житель", "Полный цикл"],
                          [["Без удаления" if r["removed_node"] == "none" else NAMES[r["removed_node"]],
                            "Есть" if r["intake_path"] == "true" else "Нет",
                            "Есть" if r["response_path"] == "true" else "Нет",
                            "Работает" if r["system_operational"] == "true" else "Нарушен"] for r in failures])
    matrix_table = table(["Отправитель ↓ / Получатель →"] + [NAMES[n] for n in nodes],
                         [[NAMES[a]] + [matrix[a][b] for b in nodes] for a in nodes])
    edge_table = table(["Откуда → куда", "Что передаётся", "Тип потока"],
                       [[NAMES[e["source"]] + " → " + NAMES[e["target"]], e["flow"],
                         FLOW_NAMES[e["mission"]]] for e in edges])
    timing_table = table(["Отказ", "Обнаружение, мин", "Продолжительность отдельной активности, ч", "Остаток после обнаружения, мин"],
                         [[NAMES[r["failure_node"]], r["detect_after_min"], f'{r["survives_hours"]:g}',
                           f'{r["activity_outlasts_detection_min"]:g}'] for r in timing])
    dispatch = next(d for d in degrees if d["node"] == "dispatcher")
    critical_text = ", ".join(critical) or "нет при выбранных маршрутах"
    first_entry = (input_path[1] if input_path and len(input_path) > 1 else None)
    if base_ok and first_entry and NAMES[first_entry] in critical:
        entry_text = f"В рассматриваемом графе **{NAMES[first_entry].lower()} — первая критическая внутренняя вершина на пути нового обращения**. Её удаление лишает жителя рабочего маршрута подачи заявки. При этом другие критические вершины также необходимы для полного цикла."
    elif base_ok:
        entry_text = "Точка входа не является единственной критической вершиной по самому факту расположения: вывод делается по таблице удаления."
    else:
        entry_text = "**Исходный граф уже не обеспечивает полный цикл.** Поэтому отсутствие маршрута после удаления само по себе не доказывает, что именно удаление вызвало отказ."
    dispatcher_example = " + ".join(str(matrix["dispatcher"][n]) for n in nodes)
    report = f"""# Лабораторная работа № 4

## Граф связей и матрица: обращения жильцов в УК

> **Главный результат:** {len(nodes)} вершины, {edge_count} направленных рёбер. Критические внутренние вершины: **{critical_text}**. Вывод получен проверкой маршрутов до и после удаления каждой вершины.

![Граф системы с подписями потоков](lab4_graph.svg)

### 1. Цель работы и границы системы

**Цель:** представить систему графом, рассчитать степени вершин по матрице смежности и определить точки отказа расчётом.

**Функция системы:** принять обращение жильца, передать его в работу и вернуть жильцу номер и статус. Полный информационный цикл считается работающим, только если доступны оба обязательных маршрута.

В качестве понятного примера можно взять неисправность лифта из лабораторной № 3: житель сообщает о сбое, обращение регистрируют, УК организует работу обслуживающей организации и возвращает информацию о ходе заявки. Это учебный пример, а не установленный факт конкретного обращения.

В этой работе УК показана укрупнённо: координация специалистов находится внутри этой вершины. Технический ремонт, фактическое время обслуживания и внутреннее устройство лифтовой организации не моделируются. Реестр включён как информационный элемент — вершинами графа могут быть и люди, и хранилища данных.

### 2. Вершины и смысл связей

| ID | Вершина | Функция в модели |
| --- | --- | --- |
| resident | Житель | Источник обращения и получатель ответа |
| dispatcher | Диспетчер | Приём, уточнение и передача сведений |
| requests | Реестр заявок | Хранение карточки, очереди и статуса |
| uk | УК | Организация исполнения и передача результата |

Все связи **направленные**. По ним передаются данные и рабочие поручения; перемещение людей, материалов или денег в этот граф не включено.

{edge_table}

Исходная таблица связей: [lab4_edges.csv](lab4_edges.csv). Цвет стрелки показывает тип потока; направление указано наконечником. Названия потоков на рисунке считываются из той же таблицы.

### 3. Матрица смежности

Матрица хранится отдельным файлом данных [lab4_adjacency.csv](lab4_adjacency.csv), а ниже показана для чтения.

Правило: **Aᵢⱼ = 1**, если есть связь из вершины i в вершину j; иначе **Aᵢⱼ = 0**. Строка соответствует отправителю, столбец — получателю. Петли на саму вершину в этой модели не используются.

{matrix_table}

Наличие связи в обе стороны не означает одинаковое содержание: к УК идёт заявка, обратно — сведения о назначении и результате. Матрица фиксирует только наличие рёбер; их смысл хранится в таблице связей.

### 4. Расчёт степеней

- **Исходящая степень d⁺(i)** — сумма строки i.
- **Входящая степень d⁻(i)** — сумма столбца i.
- **Суммарная степень d(i)** = d⁺(i) + d⁻(i).

Например, для диспетчера исходящая степень равна **{dispatcher_example} = {dispatch["out_degree"]}**, входящая — **{dispatch["in_degree"]}**, суммарная — **{dispatch["total_degree"]}**.

{degree_table}

Контроль расчёта: сумма входящих степеней = **{sum(d["in_degree"] for d in degrees)}**, сумма исходящих = **{sum(d["out_degree"] for d in degrees)}**. Обе суммы равны числу направленных рёбер — **{edge_count}**. Сумма полных степеней равна **{sum(d["total_degree"] for d in degrees)}**, то есть удвоенному числу рёбер.

Максимальная суммарная степень — **{highest}**; её имеют: **{leaders}**. Это показывает число непосредственных связей, но не доказывает максимальную нагрузку или минимальную пропускную способность.

![Матрица смежности и диаграмма степеней](lab4_analysis.svg)

Числовой результат: [lab4_degrees.csv](lab4_degrees.csv).

### 5. Проверка точек отказа

**Два обязательных маршрута исходной системы:**

1. Подача заявки: **{path_label(input_path)}**.
2. Возврат информации: **{path_label(output_path)}**.

Для первого маршрута используются связи типа intake. Для второго — **processing и response вместе**: статус должен пройти от УК через реестр к диспетчеру и затем жильцу.

Скрипт сначала проверяет граф без удаления. Затем по очереди удаляет каждую внутреннюю вершину вместе с её входящими и исходящими рёбрами и повторяет поиск путей в ширину. Житель задаёт внешний источник и получателя, поэтому не включён в тест внутренних отказов.

{failure_table}

Результат сохранён в [lab4_failures.csv](lab4_failures.csv); строка **none** обозначает исходный граф без удаления.

{entry_text}

**Критичность по данному тесту:** {critical_text}. Отсутствие хотя бы одного из двух маршрутов означает потерю заданной функции полного цикла. Это вывод о структуре модели, а не утверждение, что вся деятельность УК мгновенно прекращается: ранее назначенные работы могут продолжаться.

### 6. Временные последствия: только сценарные допущения

Эти оценки сохранены из исходной модели как отдельный сценарий. Они не выводятся из матрицы и не являются измерениями, SLA или нормативами конкретной УК. Исходные значения и их обоснование находятся в [lab4_timing_assumptions.csv](lab4_timing_assumptions.csv).

{timing_table}

После отказа диспетчера предполагается продолжение обработки ранее переданных заявок; после отказа реестра — уже назначенных работ. После отказа УК в сценарии продолжаются приём обращений и накопление очереди.

Остаточное время отдельной активности рассчитывается так:

**max(0, продолжительность в часах × 60 − время обнаружения в минутах).**

Например, для исходного сценария диспетчера: 8 × 60 − 15 = **465 минут**. Продолжение отдельной активности не означает сохранение полного информационного цикла.

Расчёт: [lab4_failure_timing.csv](lab4_failure_timing.csv). При изменении временных допущений конкретные значения пересчитываются; сам структурный тест отказа от них не зависит.

### 7. Как воспроизвести результат

Нужен Python 3.9 или новее. Внешние библиотеки для расчёта и построения SVG не требуются.

Из папки с файлами выполните:

    python lab4_analyze.py

Скрипт [lab4_analyze.py](lab4_analyze.py):

1. проверяет состав матрицы и соответствие таблице связей;
2. пересчитывает степени и оба маршрута исходного графа;
3. проверяет последствия удаления внутренних вершин;
4. пересчитывает временные допущения;
5. заново создаёт CSV-результаты, обе SVG-иллюстрации и этот отчёт.

**Что можно менять:** значения 0/1 в матрице и соответствующие связи в таблице потоков. Оба файла должны описывать один граф; несогласованность вызывает понятную ошибку. Время обнаружения и остаточную активность меняют отдельно в файле допущений. Текстовые пояснения в отчёте формируются функцией render_report в скрипте.

Проверки расчёта запускаются командой:

    python -m unittest -v test_lab4_analyze.py

Тесты проверяют работу обоих исходных маршрутов, отказ диспетчера, эффект резервного пути, нарушенный исходный граф и согласованность входных данных.

### 8. Вывод и возможное улучшение

В текущем графе максимальную степень имеют **{leaders}**, но список точек отказа определяется отдельным экспериментом: **{critical_text}**.

Чтобы уменьшить зависимость от диспетчера, в качестве гипотезы можно добавить резервную регистрацию и получение статуса напрямую через реестр. Для проверки такого изменения требуется добавить **оба направления**, описать передаваемые данные и заново выполнить расчёт. Это предложение по изменению модели, а не уже существующий канал УК.

Для вывода о реальном узком месте по скорости нужны дополнительные измерения: число заявок, время обработки и доступная мощность каждого звена. Настоящая работа проверяет **структурную уязвимость связей**.
"""
    # Keep one source of truth for the illustrative timing calculation.
    row = next(r for r in timing if r["failure_node"] == "dispatcher")
    report = report.replace("8 × 60 − 15 = **465 минут**",
                            f'max(0, {row["survives_hours"]:g} × 60 − {row["detect_after_min"]}) = **{row["activity_outlasts_detection_min"]:g} минут**')
    (base / "lab4_report.md").write_text(report, encoding="utf-8")

def main(base=BASE_DIR):
    nodes, matrix, edges, timing_inputs = read_inputs(base)
    degrees = calculate_degrees(nodes, matrix)
    failures = analyze_failures(nodes, edges)
    timing = calculate_timing(timing_inputs)
    write_csv(base / "lab4_degrees.csv", ["node", "in_degree", "out_degree", "total_degree"], degrees)
    write_csv(base / "lab4_failures.csv", ["removed_node", "intake_path", "response_path", "system_operational", "result"], failures)
    write_csv(base / "lab4_failure_timing.csv", ["failure_node", "detect_after_min", "survives_hours", "surviving_activity", "activity_outlasts_detection_min", "basis"], timing)
    render_graph(base, nodes, matrix, edges, degrees, failures)
    render_analysis(base, nodes, matrix, degrees)
    render_report(base, nodes, matrix, edges, degrees, failures, timing)
    print("Baseline routes:", failures[0]["intake_path"], failures[0]["response_path"])
    print("Critical internal nodes:", ", ".join(r["removed_node"] for r in failures[1:] if r["result"] == "Критическая точка отказа") or "none")
    print("Updated: 3 CSV result files, 2 SVG figures, lab4_report.md")

if __name__ == "__main__":
    main()
