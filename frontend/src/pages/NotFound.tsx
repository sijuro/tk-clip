import { Link } from "react-router-dom";
import { Compass } from "lucide-react";
import { EmptyState } from "../components/ui";

export function NotFound() {
  return (
    <EmptyState
      icon={Compass}
      title="Página no encontrada"
      description="El enlace no existe o ha cambiado."
      action={
        <Link to="/" className="btn-primary">
          Volver al resumen
        </Link>
      }
    />
  );
}
