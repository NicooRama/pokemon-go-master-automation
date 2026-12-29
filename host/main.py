"""CLI de pogo-automation.

  py main.py open-gifts                    solo abre regalos (con pin/despin)
  py main.py send-gifts                    solo envía regalos (pin/despin en los primeros 3)
  py main.py gifts                         abre y envía en la misma pasada
  py main.py hearts [--below-cp N]         corazones de compañero recorriendo los BFU
  py main.py pvp [--search Q] [--dry-run]  evalúa IV para PvP y renombra los aptos (S2-99.5%)
  py main.py screenshot [-o archivo.png]   guarda una captura del celular
  py main.py template NOMBRE [--image f]   recorta un template con el mouse
  py main.py detect [--image f]            muestra qué templates se ven en pantalla
  py main.py profiles                      perfiles de pantalla (JSON)
  py main.py train ACCION ...              entrenar un perfil de pantalla nuevo (lo usa la interfaz)
  py main.py tap X Y                       toque de prueba (coordenadas 0..1)
  py main.py swipe X1 Y1 X2 Y2 [MS]        swipe de prueba
  py main.py type TEXTO                    escribe texto (en el campo con foco)
  py main.py key back|enter|del|move_end   tecla de prueba

Opciones globales (antes del comando):
  --config config.yaml   archivo de configuración (default)
  --serial SERIAL        dispositivo adb a usar (pisa los `serial` de la config)
  --touch adb|esp32      backend de toques (pisa touch.backend)
  --profile ID           perfil de pantalla (host/profiles/ID; pisa `profile` de la config)
  --control-stdin        acepta pause/resume/stop por stdin (lo usa la GUI)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time

import cv2
import yaml

from pogo import control
from pogo import profiles
from pogo.bot import Bot
from pogo.control import StopRequested
from pogo.capture import create_capture
from pogo.touch import create_touch
from pogo.vision import Vision

HERE = os.path.dirname(os.path.abspath(__file__))


def load_config(path: str) -> dict:
    if not os.path.exists(path):
        sys.exit(f"No existe {path}. Copiá config.example.yaml a config.yaml y editalo.")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def apply_overrides(cfg: dict, args) -> None:
    """--serial y --touch de la línea de comandos pisan lo de config.yaml."""
    if args.touch:
        cfg.setdefault("touch", {})["backend"] = args.touch
    if args.serial:
        for section, backends in (("touch", ("adb",)), ("capture", ("adb", "scrcpy", "scrcpy_stream"))):
            sec = cfg.setdefault(section, {})
            for b in backends:
                sec[b] = {**(sec.get(b) or {}), "serial": args.serial}


def apply_profile(cfg: dict, args) -> None:
    """Templates y coordenadas del perfil de pantalla elegido (host/profiles/<id>)."""
    pid = getattr(args, "profile", None) or cfg.get("profile") or profiles.DEFAULT_PROFILE
    if not profiles.exists(pid):
        sys.exit(f"No existe el perfil de pantalla '{pid}' (hay: "
                 f"{', '.join(p['id'] for p in profiles.list_profiles()) or 'ninguno'})")
    profiles.apply(cfg, pid)
    logging.getLogger("pogo").debug("Perfil de pantalla: %s", pid)


def make_vision(cfg: dict) -> Vision:
    v = cfg.get("vision", {})
    dirs = v.get("templates_dirs") or [os.path.join(HERE, v.get("templates_dir", "templates"))]
    return Vision(
        templates_dir=dirs,
        reference_width=v.get("reference_width", 1080),
        default_threshold=v.get("default_threshold", 0.85),
    )


def read_frame(cfg: dict, image: str | None):
    if image:
        img = cv2.imread(image)
        if img is None:
            sys.exit(f"No pude leer {image}")
        return img
    cap = create_capture(cfg["capture"])
    cap.connect()
    try:
        return cap.grab()
    finally:
        cap.close()


# ------------------------------------------------------------------ comandos

def cmd_open_gifts(cfg: dict, args) -> None:
    run_gifts(cfg, open_=True, send=False)


def cmd_send_gifts(cfg: dict, args) -> None:
    run_gifts(cfg, open_=False, send=True)


def cmd_gifts(cfg: dict, args) -> None:
    g = cfg.get("gifts", {})
    run_gifts(cfg, open_=g.get("open", True), send=g.get("send", True))


def run_gifts(cfg: dict, open_: bool, send: bool) -> None:
    from pogo.flows.gifts import GiftRunner

    gifts_cfg = {**cfg.get("gifts", {}), "open": open_, "send": send}

    capture = create_capture(cfg["capture"])
    touch = create_touch(cfg["touch"])
    capture.connect()
    touch.connect()
    try:
        bot = Bot(capture, touch, make_vision(cfg), cfg.get("humanize"),
                  debug_dir=os.path.join(HERE, cfg.get("vision", {}).get("debug_dir", "debug")))
        stats = GiftRunner(bot, gifts_cfg).run()
        logging.info("Listo: %s", stats)
    finally:
        touch.close()
        capture.close()


def cmd_pvp(cfg: dict, args) -> None:
    from pogo.flows.pvp import PvpRunner

    pcfg = dict(cfg.get("pvp", {}))
    if args.search:
        pcfg["search"] = args.search
    if args.dry_run:
        pcfg["dry_run"] = True
    if args.capture:
        pcfg["capture"] = True
    pcfg["captures_dir"] = os.path.join(HERE, pcfg.get("captures_dir", "captures/pvp"))
    if args.max is not None:
        pcfg["max_pokemon"] = args.max
    if args.min_percent is not None:
        pcfg["min_percent"] = args.min_percent
    capture = create_capture(cfg["capture"])
    touch = create_touch(cfg["touch"])
    capture.connect()
    touch.connect()
    try:
        bot = Bot(capture, touch, make_vision(cfg), cfg.get("humanize"),
                  debug_dir=os.path.join(HERE, cfg.get("vision", {}).get("debug_dir", "debug")))
        runner = PvpRunner(bot, pcfg, os.path.join(HERE, pcfg.get("pokedex_path", "data/pokedex.json")))
        stats = runner.run()
        for line in stats.results:
            logging.info("  %s", line)
        logging.info("Listo: %s", stats)
    finally:
        touch.close()
        capture.close()


def cmd_hearts(cfg: dict, args) -> None:
    from pogo.flows.hearts import HeartsRunner

    hcfg = dict(cfg.get("hearts", {}))
    if args.below_cp is not None:
        hcfg["start_below_cp"] = args.below_cp
    if args.tag:
        hcfg["tag"] = args.tag
    if args.battles is not None:
        hcfg["battles"] = args.battles
    if args.max is not None:
        hcfg["max_buddies"] = args.max
    capture = create_capture(cfg["capture"])
    touch = create_touch(cfg["touch"])
    capture.connect()
    touch.connect()
    try:
        bot = Bot(capture, touch, make_vision(cfg), cfg.get("humanize"),
                  debug_dir=os.path.join(HERE, cfg.get("vision", {}).get("debug_dir", "debug")))
        digits_dir = profiles.digits_dir(cfg["profile"])
        stats = HeartsRunner(bot, hcfg, digits_dir).run()
        logging.info("Listo: %s", stats)
    finally:
        touch.close()
        capture.close()


def cmd_screenshot(cfg: dict, args) -> None:
    out = args.output or os.path.join(HERE, "screenshots", time.strftime("%Y%m%d-%H%M%S") + ".png")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    cv2.imwrite(out, read_frame(cfg, None))
    print(f"Guardado {out}")


def cmd_template(cfg: dict, args) -> None:
    frame = read_frame(cfg, args.image)
    vision = make_vision(cfg)
    # Trabajamos sobre la imagen ya reescalada a la resolución de referencia,
    # que es contra la que se compara en tiempo de ejecución.
    h, w = frame.shape[:2]
    ref_w = vision.reference_width
    frame = cv2.resize(frame, (ref_w, round(h * ref_w / w)), interpolation=cv2.INTER_AREA)
    H, W = frame.shape[:2]

    scale = min(1.0, 900 / H)  # que entre en el monitor
    view = cv2.resize(frame, (round(W * scale), round(H * scale)))
    title = f"Seleccioná '{args.name}' y apretá ENTER (C cancela)"
    x, y, bw, bh = cv2.selectROI(title, view, showCrosshair=True)
    cv2.destroyAllWindows()
    if bw == 0 or bh == 0:
        sys.exit("Cancelado")
    x, y, bw, bh = (round(v / scale) for v in (x, y, bw, bh))

    os.makedirs(vision.templates_dir, exist_ok=True)
    cv2.imwrite(os.path.join(vision.templates_dir, f"{args.name}.png"), frame[y:y + bh, x:x + bw])

    meta_path = os.path.join(vision.templates_dir, "regions.yaml")
    meta = {}
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = yaml.safe_load(f) or {}
    entry = meta.get(args.name, {}) or {}
    if args.anywhere:
        entry.pop("region", None)
    else:
        # Región de búsqueda = el recorte agrandado por un margen.
        m = args.margin
        entry["region"] = [
            round(max(0.0, x / W - m), 3), round(max(0.0, y / H - m), 3),
            round(min(1.0, (x + bw) / W + m), 3), round(min(1.0, (y + bh) / H + m), 3),
        ]
    meta[args.name] = entry
    with open(meta_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(meta, f, sort_keys=True)
    print(f"Template '{args.name}' guardado ({bw}x{bh}px) región={entry.get('region', 'toda la pantalla')}")


def cmd_detect(cfg: dict, args) -> None:
    vision = make_vision(cfg)
    if not vision.templates:
        sys.exit("No hay templates todavía (usá el comando 'template').")
    frame = vision.prepare(read_frame(cfg, args.image))
    for name in sorted(vision.templates):
        thr = vision.threshold_for(name)
        score = vision.best_score(frame, name)
        mark = "SI" if score >= thr else "  "
        print(f"[{mark}] {name:<22} score={score:.3f} umbral={thr:.2f}")


def emit(data: dict) -> None:
    """Respuesta para la interfaz: una línea de JSON en stdout."""
    sys.stdout.reconfigure(encoding="utf-8")
    print("@@JSON " + json.dumps(data, ensure_ascii=False), flush=True)


def cmd_profiles(cfg: dict, args) -> None:
    from pogo.train_manifest import SCREENS

    emit({"ok": True, "default": cfg.get("profile") or profiles.DEFAULT_PROFILE, "total_screens": len(SCREENS),
          "profiles": [{"id": p["id"], "name": p.get("name", p["id"]), "device": p.get("device") or {},
                        "based_on": p.get("based_on"), "trained": len(p.get("trained", []))}
                       for p in profiles.list_profiles()]})


def cmd_train(cfg: dict, args) -> None:
    from pogo import trainer

    serial = (cfg.get("touch", {}).get("adb") or {}).get("serial")
    pid = args.profile
    try:
        if args.action == "new":
            if not args.name:
                raise ValueError("Falta --name")
            device = {}
            if not args.no_device:
                try:
                    device = trainer.device_info(serial)
                except Exception as e:  # noqa: BLE001 - sin celular igual se puede crear
                    logging.getLogger("pogo").warning("No pude leer el modelo del celular: %s", e)
            p = profiles.create(args.name, args.base or profiles.DEFAULT_PROFILE, device)
            emit({"ok": True, "profile": p["id"]})
            return
        if not pid:
            raise ValueError("Falta --profile")
        if args.action == "status":
            emit({"ok": True, **trainer.status(pid)})
        elif args.action == "shot":
            emit({"ok": True, **trainer.shot(pid, args.screen, serial)})
        elif args.action == "save":
            payload = json.loads(sys.stdin.readline() if args.payload == "-" else args.payload)
            emit({"ok": True, **trainer.save(pid, args.screen, payload)})
        elif args.action == "check":
            emit({"ok": True, "scores": trainer.check(pid, args.screen)})
        elif args.action == "delete":
            profiles.delete(pid)
            emit({"ok": True})
    except Exception as e:  # noqa: BLE001 - la interfaz muestra el mensaje
        logging.getLogger("pogo").debug("train", exc_info=True)
        emit({"ok": False, "error": str(e)})
        sys.exit(1)


def cmd_tap(cfg: dict, args) -> None:
    with create_touch(cfg["touch"]) as t:
        t.tap(args.x, args.y)
    print("OK")


def cmd_swipe(cfg: dict, args) -> None:
    with create_touch(cfg["touch"]) as t:
        t.swipe(args.x1, args.y1, args.x2, args.y2, args.ms)
    print("OK")


def cmd_type(cfg: dict, args) -> None:
    with create_touch(cfg["touch"]) as t:
        t.type_text(args.text)
    print("OK")


def cmd_key(cfg: dict, args) -> None:
    with create_touch(cfg["touch"]) as t:
        t.press_key(args.key)
    print("OK")


def main() -> None:
    p = argparse.ArgumentParser(description="Automatización de Pokémon GO")
    p.add_argument("--config", default=os.path.join(HERE, "config.yaml"))
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--serial", help="dispositivo adb (adb devices)")
    p.add_argument("--touch", choices=["adb", "esp32"], help="backend de toques")
    p.add_argument("--profile", help="perfil de pantalla (host/profiles/ID)")
    p.add_argument("--control-stdin", action="store_true", help="pause/resume/stop por stdin")
    # -v también después del comando (main.py gifts -v); SUPPRESS para no pisar el global
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("open-gifts", parents=[common], help="solo abrir regalos")
    sub.add_parser("send-gifts", parents=[common], help="solo enviar regalos")
    sub.add_parser("gifts", parents=[common], help="abrir y enviar en la misma pasada")

    s = sub.add_parser("hearts", parents=[common], help="corazones de compañero (lista BFU)")
    s.add_argument("--below-cp", type=int, help="retomar: solo compañeros con PC menor a este")
    s.add_argument("--tag", help="etiqueta a recorrer (default: la de config, BFU)")
    s.add_argument("--battles", type=int, help="batallas por compañero (default 3)")
    s.add_argument("--max", type=int, help="cuántos compañeros atender como máximo")

    s = sub.add_parser("pvp", parents=[common], help="evaluar para PvP y renombrar los aptos")
    s.add_argument("--search", help="búsqueda del almacenamiento (default: la de config, age0)")
    s.add_argument("--dry-run", action="store_true", help="evaluar sin renombrar")
    s.add_argument("--capture", action="store_true",
                   help="no renombrar: guardar una captura de cada apto en captures/pvp (se ven en la interfaz)")
    s.add_argument("--max", type=int, help="cuántos Pokémon evaluar como máximo")
    s.add_argument("--min-percent", type=float, help="porcentaje mínimo para ser apto (default 99)")

    s = sub.add_parser("screenshot", parents=[common], help="guardar captura")
    s.add_argument("-o", "--output")

    s = sub.add_parser("template", parents=[common], help="recortar un template")
    s.add_argument("name")
    s.add_argument("--image", help="usar una imagen en vez de capturar")
    s.add_argument("--margin", type=float, default=0.05, help="margen de la región de búsqueda (0..1)")
    s.add_argument("--anywhere", action="store_true", help="buscar en toda la pantalla")

    s = sub.add_parser("detect", parents=[common], help="diagnóstico de templates")
    s.add_argument("--image")

    s = sub.add_parser("type", parents=[common], help="escribir texto de prueba")
    s.add_argument("text")
    s = sub.add_parser("key", parents=[common], help="tecla de prueba")
    s.add_argument("key", choices=["back", "enter", "del", "move_end"])

    sub.add_parser("profiles", parents=[common], help="perfiles de pantalla (JSON)")

    s = sub.add_parser("train", parents=[common], help="entrenar un perfil de pantalla (JSON, lo usa la interfaz)")
    s.add_argument("action", choices=["new", "status", "shot", "save", "check", "delete"])
    s.add_argument("--name", help="new: nombre del perfil")
    s.add_argument("--base", help="new: perfil base (default moto_g85)")
    s.add_argument("--no-device", action="store_true", help="new: no leer modelo/tamaño por adb")
    s.add_argument("--screen", help="shot/save/check: id de la pantalla")
    s.add_argument("--payload", default="-", help="save: JSON (o - para leerlo de stdin)")

    s = sub.add_parser("tap", parents=[common], help="toque de prueba")
    s.add_argument("x", type=float)
    s.add_argument("y", type=float)

    s = sub.add_parser("swipe", parents=[common], help="swipe de prueba")
    for n in ("x1", "y1", "x2", "y2"):
        s.add_argument(n, type=float)
    s.add_argument("ms", type=int, nargs="?", default=300)

    args = p.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    cfg = load_config(args.config)
    apply_overrides(cfg, args)
    if args.cmd not in ("profiles", "train", "tap", "swipe", "type", "key"):
        apply_profile(cfg, args)
    if args.control_stdin:
        control.listen_stdin()
    commands = {"open-gifts": cmd_open_gifts, "send-gifts": cmd_send_gifts, "gifts": cmd_gifts, "hearts": cmd_hearts,
                "pvp": cmd_pvp,
                "screenshot": cmd_screenshot, "template": cmd_template, "detect": cmd_detect, "tap": cmd_tap,
                "swipe": cmd_swipe, "type": cmd_type, "key": cmd_key, "profiles": cmd_profiles, "train": cmd_train}
    try:
        commands[args.cmd](cfg, args)
    except (StopRequested, KeyboardInterrupt):
        logging.warning("Detenido por el usuario")
        sys.exit(130)


if __name__ == "__main__":
    main()
