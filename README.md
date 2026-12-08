# Fan Control

Fan Control es un programa de escritorio con ventana propia, instaladores para Windows, macOS Apple Silicon y Ubuntu/Linux, y monitorización de hardware desde un servicio local incluido. Al abrir la app se inicia la interfaz directamente; no abre una pestaña del navegador ni hace falta instalar Python o Node.js.

## Descargas

Los paquetes aparecen en la sección **Releases → Assets** de GitHub:

- Windows 10/11: ejecutable portátil `FanControl-windows-x64.exe`.
- Ubuntu/Linux x64: `FanControl-linux-x64.AppImage`.
- macOS Apple Silicon: `FanControl-macos-arm64.dmg` o `.zip`.

La compilación de GitHub Actions produce esos paquetes al publicar una etiqueta `v*`. Para regenerar los instaladores de una versión ya creada, abre **Actions → Build desktop downloads → Run workflow**, selecciona `main` y escribe la etiqueta existente en `release_tag` (por ejemplo, `v0.1.0`). Al terminar, los paquetes quedan en **Releases → Assets**.

## Compatibilidad del hardware

El control físico depende de la placa, firmware, controladores y permisos del equipo. La app solo ofrece control cuando detecta una interfaz compatible.

### Ubuntu / Linux

Lee sensores y ventiladores estándar de `/sys/class/hwmon`. Para cambiar PWM el kernel debe exponer `pwmN` y `pwmN_enable`. No todos los equipos exponen control PWM. Puede requerirse permiso elevado para modificarlo; en ese caso el equipo o la política de permisos debe autorizar esa operación.

### Windows 10/11

Necesita [Libre Hardware Monitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) ejecutándose con **Options → Remote Web Server** activo en el puerto local 8085. Fan Control enlaza con ese servicio y solo cambia sensores `Control` que el monitor y el hardware expongan. Algunas lecturas requieren iniciar el monitor como administrador; en ciertos equipos solo habrá monitorización.

### macOS

El adaptador se enlaza con la utilidad CLI [`fan`](https://github.com/SirGian99/mac-fan-control), que debe instalarse y estar en `PATH`. Esa utilidad declara soporte para Apple Silicon; SMC y control manual dependen del modelo. Comprueba primero `fan status`. La escritura requiere autorización de `sudo`; si no está autorizada, la app informa del error y no envía la orden.

## Perfiles

- **Automático** devuelve el ventilador al control del hardware.
- **Silencioso** solicita 55 %, **Rendimiento** 85 % y **Personalizado** usa el deslizador (50–100 %).
- Linux convierte el porcentaje al rango PWM expuesto por el kernel. Windows lo pasa al control de Libre Hardware Monitor. Mac lo convierte al rango RPM que informa el SMC.

Los perfiles son niveles fijos, no curvas térmicas. Comprueba temperaturas y respuesta del equipo después de cualquier cambio.

## Desarrollo

La app usa Electron para su ventana de escritorio y Python estándar para el servicio local. Para ejecutarla desde el código fuente se necesita Python 3.10+ y Node.js 24:

```bash
npm install
npm start
```

Para compilar localmente, primero genera el ejecutable del agente con PyInstaller y colócalo en `agent-dist/`; después usa `npm run dist:win`, `npm run dist:linux` o `npm run dist:mac` en el sistema correspondiente. GitHub Actions automatiza esos pasos en máquinas de compilación separadas.

## Publicar en GitHub

La fuente de esta app está publicada en [friedpotatos111/fan-control](https://github.com/friedpotatos111/fan-control). Para crear una versión nueva, compara primero los cambios con la última etiqueta y confirma el lanzamiento. Después publica la nueva etiqueta para que Actions compile y adjunte los instaladores:

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
```

La licencia del código de este proyecto es MIT; consulta [LICENSE](LICENSE).
