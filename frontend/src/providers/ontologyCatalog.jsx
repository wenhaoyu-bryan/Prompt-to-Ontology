import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api } from "./dataProvider";

const OntologyCatalogContext = createContext(null);
export const REFERENCE_ONTOLOGY = "pet-food";

export function ontologyName(ontology, zh) {
  if (ontology.id === "retail-returns") return zh ? "退货政策" : ontology.name || "Return policies";
  if (ontology.id === REFERENCE_ONTOLOGY) return zh ? "宠物食品" : ontology.name || "Pet Food";
  return ontology.name;
}

export function OntologyCatalogProvider({ children }) {
  const [ontologies, setOntologies] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const request = useRef(null);

  const reload = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError(false);
    try {
      const { data } = await api.get("/ontology/catalog", { signal: controller.signal });
      if (!controller.signal.aborted) setOntologies(data.ontologies);
    } catch {
      if (!controller.signal.aborted) setError(true);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    reload();
    return () => request.current?.abort();
  }, [reload]);

  async function create(values) {
    const { data } = await api.post("/ontology/catalog", values);
    setOntologies((current) => [...current.filter(({ id }) => id !== data.id), data]);
    return data;
  }

  return (
    <OntologyCatalogContext.Provider value={{ ontologies, loading, error, reload, create }}>
      {children}
    </OntologyCatalogContext.Provider>
  );
}

export function useOntologyCatalog() {
  return useContext(OntologyCatalogContext);
}
