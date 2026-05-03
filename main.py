import logging
import sys

# Importar la clase principal de la interfaz desde el módulo ui
from ui.app import VicarApp

# Configuración básica de logging para que puedas ver los errores en la terminal
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)


def main():
    try:
        # 1. Instanciar la aplicación
        app = VicarApp()

        # 2. Iniciar el bucle principal de CustomTkinter (esto abre la ventana)
        app.mainloop()

    except Exception as e:
        logging.critical(f"Error fatal al iniciar la aplicación: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()