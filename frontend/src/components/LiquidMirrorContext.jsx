import React, { createContext, useContext } from "react";

const LiquidMirrorContext = createContext({
  scrollContainerRef: null,
  mirrorSourceRef: null,
});

export function LiquidMirrorProvider({ scrollContainerRef, mirrorSourceRef, children }) {
  return (
    <LiquidMirrorContext.Provider value={{ scrollContainerRef, mirrorSourceRef }}>
      {children}
    </LiquidMirrorContext.Provider>
  );
}

export function useLiquidMirror() {
  return useContext(LiquidMirrorContext);
}
