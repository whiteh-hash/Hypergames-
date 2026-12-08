"""Errores tipados compartidos por el agente de autoría Godot."""
class LlmPlanError(Exception):
    """Fallo explícito del proveedor o del contrato de autoría; sin fallback."""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
