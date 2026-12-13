# Monitor Horario de Propiedades en Venta · Mar del Plata

Aplicación web **online y gratuita** que se actualiza automáticamente **cada hora** recolectando propiedades en venta en **Mar del Plata** a partir de las inmobiliarias listadas en [`estudioinmobiliariopropiedades.com.ar`](https://estudioinmobiliariopropiedades.com.ar/buenos-aires/mar-del-plata/inmobiliarias/).

## Criterios configurados
- **Operación:** Venta
- **Tipos:** Casa, Chalet, PH, Dúplex, Tríplex
- **Precio:** USD 70.000 a USD 140.000
- **Ubicación:** Toda la ciudad de Mar del Plata
- **Requisitos:** Mínimo 2 dormitorios, mínimo 1 cochera, mínimo 70 m² construidos, patio y apto crédito.
- **Visualización:** Tabla con Fotos (con galería ampliable), Dirección, Costo, Inmobiliaria o Dueño y Enlace directo.

---

## Cómo ponerla online GRATIS (GitHub Pages + GitHub Actions)

No necesitás instalar servidores ni dejar tu PC encendida. Seguí estos 3 pasos:

1. **Creá un repositorio público gratuito en GitHub** (por ejemplo `mdp-propiedades-tracker`) en [github.com/new](https://github.com/new).
2. **Subí los archivos de esta carpeta** al repositorio (podés hacerlo desde GitHub en el botón *"Add file → Upload files"* o con `git push` si instalás Git).
3. **Activá GitHub Pages y los permisos de Actions:**
   - En tu repositorio andá a **Settings → Pages → Build and deployment**.
   - Elegí **Source: Deploy from a branch**, rama **`main`** y carpeta **`/docs`**, y guardá.
   - En **Settings → Actions → General → Workflow permissions**, seleccioná **Read and write permissions** y guardá.
   - En la pestaña **Actions**, hacé clic en **"Actualizar Propiedades Mar del Plata (Cada Hora)" → Run workflow** para ejecutar la primera actualización online.

En ~1 minuto tu web quedará online en `https://<tu-usuario>.github.io/mdp-propiedades-tracker/` y se actualizará automáticamente **cada hora en punto**.

---

## Cómo ejecutar localmente en tu PC

```powershell
# 1. Instalar dependencias
python -m pip install -r requirements.txt

# 2. Relevar inmobiliarias de Mar del Plata desde estudioinmobiliariopropiedades.com.ar
python -m scraper.discover_agencies

# 3. Recolectar y filtrar propiedades
python -m scraper.scrape_properties

# 4. Abrir la tabla web localmente en http://localhost:8000
python -m http.server 8000 --directory docs
```

## Pruebas unitarias

```powershell
python -m unittest discover -s tests -v
```
