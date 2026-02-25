# AviFormula 🐔

Formulador de alimento para aves al mínimo costo con Programación Lineal.

## Arquitectura elegida

```
aviformula/
├── app.py              ← Backend Flask + Solver LP (scipy HiGHS)
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── data/
│   ├── ingredients.json    ← Composición nutricional de ingredientes (editable)
│   └── requirements.json   ← Requerimientos por fase (editable)
└── templates/
    └── index.html          ← Frontend completo (mobile-first, sin build step)
```

**Por qué esta arquitectura:**
- **Sin base de datos**: los datos son JSON editables → el productor puede abrir el archivo y cambiar precios/composiciones sin código.
- **Solver HiGHS** (via scipy): el más rápido disponible en Python, sin licencia, resuelve formulaciones de 20 ingredientes en <10ms.
- **Frontend en 1 archivo HTML**: funciona en celular con internet limitado, no requiere npm/node.
- **Docker**: un comando para desplegar en cualquier máquina/VPS.

---

## Opción A: Correr local en VS Code

### Requisitos
- Python 3.10+
- VS Code con extensión Python

### Pasos

```bash
# 1. Clonar / descomprimir el proyecto
cd aviformula

# 2. Crear entorno virtual
python -m venv venv

# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

# 3. Instalar dependencias
pip install -r requirements.txt

# 4. Correr
python app.py
```

Abrir navegador en: http://localhost:5000

### Depurar en VS Code
Crear `.vscode/launch.json`:
```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "AviFormula",
      "type": "python",
      "request": "launch",
      "program": "app.py",
      "env": {"FLASK_ENV": "development"}
    }
  ]
}
```

---

## Opción B: Docker (recomendado para producción)

### Requisitos
- Docker Desktop o Docker Engine

### Un comando

```bash
docker compose up --build
```

Abrir: http://localhost:5000

### Para correr en segundo plano:
```bash
docker compose up -d --build
```

### Para detener:
```bash
docker compose down
```

---

## Editar datos sin tocar código

### Cambiar precios o composición de ingredientes
Editar `data/ingredients.json`. Cada ingrediente tiene:
```json
{
  "id": "maiz_amarillo",
  "name": "Maíz Amarillo",
  "default_price": 280,        ← precio por tonelada
  "min_inclusion": 0,          ← % mínimo en la dieta
  "max_inclusion": 70,         ← % máximo en la dieta
  "nutrients": {
    "em_kcal": 3380,           ← kcal/kg
    "proteina": 8.5,           ← % tal como está
    ...
  }
}
```

### Cambiar requerimientos nutricionales
Editar `data/requirements.json`. Cada fase:
```json
"pollo_inicio": {
  "label": "Pollo de Engorde — Inicio",
  "nutrients": {
    "em_kcal": {"min": 3000, "max": 3200, "unit": "kcal/kg"},
    "proteina": {"min": 22.0, "max": 24.0, "unit": "%"},
    ...
  }
}
```

### Añadir nueva fase (ej: línea genética Ross 308)
Agregar una nueva entrada en `data/requirements.json` con la misma estructura.

### Añadir nuevo nutriente (ej: treonina)
1. Agregar `"treonina": valor` a `nutrients` de cada ingrediente en `ingredients.json`
2. Agregar `"treonina": {"min": X, "unit": "%"}` en los requerimientos de cada fase
3. Agregar `'treonina'` a `NUTRIENT_ORDER` en `index.html` (línea ~300) y su label en `NUTRIENT_LABELS`

---

## API endpoints

### GET /api/phases
Lista de fases disponibles.

### GET /api/ingredients
Lista completa de ingredientes con composición.

### GET /api/requirements/{phase_id}
Requerimientos nutricionales de una fase.

### POST /api/optimize
**Request:**
```json
{
  "phase_id": "pollo_inicio",
  "available_ids": ["maiz_amarillo", "soja_harina_46", "carbonato_calcio", 
                    "fosfato_bicalcico", "sal", "metionina_dl", "premix_broiler"],
  "prices": {
    "maiz_amarillo": 295,
    "soja_harina_46": 580
  }
}
```

**Response exitosa:**
```json
{
  "status": "optimal",
  "overall": "CUMPLE",
  "cost_per_ton": 312.45,
  "phase_label": "Pollo de Engorde — Inicio (1–21 días)",
  "recipe": [
    {
      "id": "maiz_amarillo",
      "name": "Maíz Amarillo",
      "inclusion_pct": 58.32,
      "inclusion_kg_ton": 583.2,
      "price": 295,
      "cost_contribution": 172.04,
      "nutrient_contribution": {
        "em_kcal": 1970.4,
        "proteina": 4.96,
        "calcio": 0.017,
        ...
      }
    }
  ],
  "nutrient_balance": {
    "em_kcal": {
      "value": 3001.2, "req_min": 3000, "req_max": 3200,
      "status": "ok", "diff_min": 1.2
    }
  },
  "alerts": []
}
```

**Response infactible:**
```json
{
  "status": "infeasible",
  "message": "No existe solución factible con los ingredientes y restricciones actuales.",
  "issues": [
    {
      "nutrient": "calcio",
      "type": "deficit",
      "required_min": 0.9,
      "max_achievable": 0.003,
      "message": "No se puede alcanzar el mínimo de 0.9 para Calcio (máximo posible: 0.003)"
    }
  ],
  "suggestions": ["Añadir Carbonato de Calcio o Conchilla Molida"]
}
```

### POST /api/export/csv
Descarga CSV con la receta. Body: `{"result": <resultado de /optimize>}`

---

## Notas de despliegue en producción

1. Para servir con gunicorn en lugar de Flask dev server:
   ```bash
   pip install gunicorn
   gunicorn -w 2 -b 0.0.0.0:5000 app:app
   ```

2. Para HTTPS en un VPS: usar nginx como reverse proxy con Certbot.

3. Autenticación: no incluida. Para añadir, implementar Flask-Login o un middleware JWT simple.
