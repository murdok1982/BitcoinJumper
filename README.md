# ⚡ Bitcoin-Monero Privacy Jumper (Cross-Chain Jumper)

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Tor-SOCKS5%20Enforced-purple?style=for-the-badge&logo=torproject" alt="Tor Enforced">
  <img src="https://img.shields.io/badge/Privacy-RingCT%20%2B%20Dirichlet-emerald?style=for-the-badge" alt="Privacy">
  <img src="https://img.shields.io/badge/Tests-13%2F13%20Passing-brightgreen?style=for-the-badge" alt="Tests">
</p>

Aplicación de escritorio con interfaz web local diseñada para la privacidad absoluta, ofuscación de transacciones y distribución de fondos entre **Bitcoin (BTC)** y **Monero (XMR)** a través de la red **Tor**, utilizando nodos propios y defensas criptográficas contra análisis de blockchain.

---

## 🧒 ¿Cómo funciona? (Explicado para un niño de 10 años)

### 🕵️‍♂️ 1. El Problema del "Cuaderno Público"
Imagina que tienes una moneda de oro mágica que tiene tu nombre grabado. Cada vez que le compras un cromo a un amigo en el patio del colegio, un detective apunta en un cuaderno gigante visible para todo el mundo:
> *"Fulanito le dio 1 moneda a Menganito a las 10:00 AM"*.

Cualquiera que lea ese cuaderno puede seguir el rastro de todas tus monedas. ¡Eso es exactamente lo que ocurre en **Bitcoin**! Todas las transacciones son públicas.

```
[Tu Hucha de Bitcoin] ---> (El Detective lo ve todo en el cuaderno) ---> [Destino]
```

---

### 🪄 2. La Solución: El Manto de Invisibilidad
¿Cómo podemos romper ese rastro para que el detective no sepa adónde fue tu dinero?  
Usamos una **máquina saltadora mágica** que hace lo siguiente:

1. **El Túnel Secreto (Tor)**: Antes de moverte, te metes por un túnel subterráneo oscuro donde nadie puede ver tu cara ni saber desde qué casa saliste (tu dirección IP).
2. **La Poción de Invisibilidad (Monero)**: Conviertes tu moneda de oro de Bitcoin en una gema mágica llamada **Monero**. Las gemas Monero tienen un poder especial: **¡son invisibles en la cadena de bloques!** Nadie puede ver cuánto valen ni a quién se las das.
3. **El Salto y el Desvío del 3%**: Guardas una pequeña parte (3%) en una hucha de seguridad externa y pasas el resto (97%) a otro bolsillo secreto.
4. **Volver al Mundo Real**: Transformas la gema invisible otra vez en monedas de Bitcoin limpias.
5. **El Reparto de Caramelos**: En lugar de darle todo el dinero a un solo cofre, lo repartes en **5 cofres distintos con cantidades aleatorias y diferentes** (por ejemplo: 18%, 27%, 14%, 23% y 18%). ¡Así el detective se vuelve loco intentando adivinar las cuentas!

---

## 🗺️ Mapa Visual del Flujo de los 5 Pasos

```mermaid
flowchart TD
    subgraph Paso 1: Origen
        A["📥 Colecta el Bitcoin de Origen"]
    end

    subgraph Paso 2: Primer Salto
        B["🔄 Cambia BTC por Monero (XMR)<br/><i>(Llega a la Billetera Interna A)</i>"]
    end

    subgraph Paso 3: Segundo Salto con Desvío
        C["🛡️ Desvío del 3% a Dirección XMR Externa"]
        D["🔒 Salto del 97% a Billetera Interna B<br/><i>(Manto de Invisibilidad RingCT)</i>"]
    end

    subgraph Paso 4: Tercer Salto
        E["🔁 Cambia Monero (B) de regreso a Bitcoin (BTC)"]
    end

    subgraph Paso 5: Distribución Despistadora
        F["🎲 Reparto Aleatorio (Dirichlet)"]
        G1["📤 Destino BTC #1"]
        G2["📤 Destino BTC #2"]
        G3["📤 Destino BTC #3"]
        G4["📤 Destino BTC #4"]
        G5["📤 Destino BTC #5"]
    end

    A -->|Túnel Tor| B
    B --> C
    B --> D
    D -->|Túnel Tor| E
    E --> F
    F --> G1
    F --> G2
    F --> G3
    F --> G4
    F --> G5

    style A fill:#f59e0b,stroke:#d97706,stroke-width:2px,color:#000
    style B fill:#3b82f6,stroke:#1d4ed8,stroke-width:2px,color:#fff
    style C fill:#ef4444,stroke:#b91c1c,stroke-width:2px,color:#fff
    style D fill:#8b5cf6,stroke:#6d28d9,stroke-width:2px,color:#fff
    style E fill:#06b6d4,stroke:#0891b2,stroke-width:2px,color:#000
    style F fill:#10b981,stroke:#047857,stroke-width:2px,color:#000
```

---

## 🛡️ Los 4 Superpoderes de Seguridad del Sistema

| Superpoder | ¿Qué hace? | ¿Por qué es importante? |
| :--- | :--- | :--- |
| 🚨 **Kill-Switch de Tor** | Si el túnel secreto de Tor se desconecta aunque sea por 1 segundo, la aplicación corta toda la conexión a internet de inmediato. | Impide que tu verdadera dirección IP se filtre a la red. |
| ⏳ **Reloj Despistador (Gaussian Delay)** | Entre cada paso, la máquina espera un tiempo aleatorio (ej. 12 segundos, luego 23 segundos...). | Evita que los detectives asocien transacciones por la hora exacta en la que suceden. |
| 🎯 **Matemáticas Exactas (Decimal)** | Todos los cálculos se hacen con precisión de Satoshis ($10^8$) y PicoMoneros ($10^{12}$). | No se pierde ni una milmillonésima de moneda por redondeos. |
| 🧹 **Borrador de Memoria RAM** | Las claves privadas se borran de la memoria del ordenador en cuanto se usan y el estado se guarda cifrado con `AES-256-GCM`. | Si alguien te roba el ordenador o se va la luz, nadie puede leer tus claves. |

---

## 💻 Arquitectura del Software

```
BitcoinJumper/
├── backend/
│   ├── config.py             # Configuración centralizada y parámetros de seguridad
│   ├── tor_manager.py        # Controlador de Tor, SOCKS5 y Kill-Switch
│   ├── crypto_client.py      # Clientes RPC para bitcoind/monerod y validador Bech32/Taproot
│   ├── distribution.py       # Algoritmo Dirichlet (reparto) y retrasos gaussianos
│   ├── swap_engine/          # Módulo de intercambios (Atomic Swaps, Tor DEX, Simulador)
│   ├── security.py           # Cifrado AES-256-GCM, KDF Argon2id y borrado de memoria
│   ├── state_machine.py      # Máquina de estados con recuperación ante fallos
│   ├── workflow_engine.py    # Motor que ejecuta los 5 pasos de forma autónoma
│   └── server.py             # Servidor FastAPI + WebSockets para la interfaz
├── frontend/                 # Interfaz visual oscura estilo cypherpunk
│   ├── index.html            # Panel de control y telemetría en tiempo real
│   ├── css/style.css         # Estilos visuales
│   └── js/app.js             # Conexión WebSocket y validación de direcciones
├── tests/                    # 13 pruebas unitarias y de integración completas
├── run_app.py                # Lanzador principal de la aplicación de escritorio
└── requirements.txt          # Lista de librerías necesarias
```

---

## 🚀 Guía Rápida de Instalación y Uso

### 1. Requisitos Previos
- **Python 3.10 o superior**
- *(Opcional)* Servicio local de **Tor** en ejecución en el puerto `9050`/`9051`.

### 2. Instalación de Dependencias
```bash
pip install -r requirements.txt
```

### 3. Iniciar la Aplicación de Escritorio
```bash
# Modo Simulación (Ideal para probar todo el flujo sin arriesgar fondos reales)
python run_app.py

# Modo Navegador Web (Si prefieres usar Chrome/Firefox en lugar de ventana nativa)
python run_app.py --browser

# Modo Mainnet (Para operar con nodos locales reales de Bitcoin y Monero)
python run_app.py --mainnet
```

### 4. Ejecutar las Pruebas Automatizadas
```bash
pytest tests/ -v
```
*(Las 13 pruebas verificarán la precisión matemática, validaciones de direcciones Bech32/Taproot, reparto estocástico, cifrado y el Kill-Switch).*

---

## ⚠️ Descargo de Responsabilidad (Disclaimer)
Este software fue desarrollado con fines educativos, de investigación en ciberseguridad, matemáticas aplicadas y preservación de la privacidad personal en redes descentralizadas. El uso del software es responsabilidad exclusiva del usuario.
