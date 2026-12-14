import { createContext, useContext, useState, useEffect, useMemo } from "react";
import { ConfigProvider, theme as antTheme } from "antd";
import enUS from "antd/locale/en_US";
import zhCN from "antd/locale/zh_CN";
import { useTranslation } from "react-i18next";

const STORAGE_MODE = "pto-theme-mode";
const ThemeContext = createContext({ mode: "light", setMode: () => {} });

export function useThemeContext() {
  return useContext(ThemeContext);
}

// Named Tag presets (blue, gold, etc.) use separate palettes in Ant Design.
// Keep legacy tags on the same surfaces as uncolored tags, including in portals.
const tagConfig = {
  styles: ({ props }) => {
    if (!props.color || props.disabled) return {};
    const solid = props.variant === "solid";
    return {
      root: {
        color: solid ? "var(--pto-card-bg)" : "var(--pto-text)",
        backgroundColor: solid ? "var(--pto-text)" : "var(--pto-hover)",
        borderColor: props.variant === "outlined" ? "var(--pto-border)" : "transparent",
      },
    };
  },
};

function workspaceTheme(dark) {
  const ink = dark ? "#EDEDEB" : "#37352F";
  const paper = dark ? "#191919" : "#FFFFFF";
  const subtle = dark ? "#222221" : "#F7F7F5";
  const selected = dark ? "#30302E" : "#EAEAE7";
  const border = dark ? "#42423F" : "#DCDCD8";
  const primary = dark ? "#E0E0DC" : ink;
  const hover = dark ? "#F3F3F0" : "#514F48";
  const active = dark ? "#CDCDC7" : "#24231F";

  // Override derived surfaces too. Generating them from a warm gray seed
  // otherwise adds a tint to alerts, selections and hover states.
  const roles = {};
  for (const role of ["Primary", "Info", "Success", "Warning", "Error"]) {
    const key = "color" + role;
    roles[key] = primary;
    roles[key + "Hover"] = hover;
    roles[key + "Active"] = active;
    roles[key + "Text"] = ink;
    roles[key + "TextHover"] = hover;
    roles[key + "TextActive"] = active;
    roles[key + "Bg"] = subtle;
    roles[key + "BgHover"] = selected;
    roles[key + "Border"] = border;
    roles[key + "BorderHover"] = ink;
  }

  return {
    algorithm: dark ? antTheme.darkAlgorithm : antTheme.defaultAlgorithm,
    token: {
      ...roles,
      colorLink: ink,
      colorLinkHover: hover,
      colorLinkActive: active,
      colorBgBase: paper,
      colorBgLayout: paper,
      colorBgContainer: paper,
      colorBgElevated: dark ? "#252525" : paper,
      colorBgSpotlight: ink,
      colorTextLightSolid: paper,
      colorText: ink,
      colorTextSecondary: dark ? "#B0AFAB" : "#73726D",
      colorTextTertiary: dark ? "#91908B" : "#76756F",
      colorBorder: border,
      colorBorderSecondary: dark ? "#343432" : "#E9E9E7",
      colorSplit: dark ? "#343432" : "#E9E9E7",
      colorFillAlter: subtle,
      colorErrorBgActive: selected,
      colorErrorBgFilledHover: selected,
      controlItemBgActive: selected,
      controlItemBgActiveHover: dark ? "#3B3B38" : "#E0E0DC",
      controlOutline: dark ? "rgba(237,237,235,0.3)" : "rgba(55,53,47,0.2)",
      borderRadius: 4,
      borderRadiusLG: 6,
      fontSize: 14,
      controlHeight: 32,
      fontFamily:
        '-apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans SC", sans-serif',
      boxShadowSecondary: "0 6px 20px rgba(0,0,0,0.09)",
    },
    components: {
      Layout: {
        siderBg: dark ? "#202020" : subtle,
        headerBg: paper,
        bodyBg: paper,
      },
      Menu: {
        itemBg: "transparent",
        itemSelectedBg: selected,
        itemSelectedColor: ink,
        itemHoverBg: dark ? "#2A2A28" : "#EEEEEB",
        itemBorderRadius: 4,
        itemHeight: 36,
        subMenuItemBg: "transparent",
      },
      Tabs: { itemSelectedColor: ink, inkBarColor: ink },
      Card: { headerFontSize: 14, bodyPadding: 20 },
      Button: {
        primaryColor: paper,
        primaryShadow: "none",
        defaultShadow: "none",
        dangerShadow: "none",
      },
      Tag: { defaultBg: dark ? "#2B2B29" : "#F1F1EF", defaultColor: ink },
      Table: {
        cellPaddingBlock: 10,
        cellPaddingInline: 12,
        headerBg: subtle,
        headerBorderRadius: 4,
      },
    },
  };
}

export default function ThemeProvider({ children }) {
  const { i18n } = useTranslation();
  const [mode, setMode] = useState(() =>
    localStorage.getItem(STORAGE_MODE) === "dark" ? "dark" : "light",
  );
  useEffect(() => {
    localStorage.setItem(STORAGE_MODE, mode);
    document.documentElement.dataset.theme = mode;
    document.documentElement.style.colorScheme = mode;
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute("content", mode === "dark" ? "#191919" : "#FFFFFF");
  }, [mode]);

  const themeConfig = useMemo(() => workspaceTheme(mode === "dark"), [mode]);
  const ctx = useMemo(() => ({ mode, setMode }), [mode]);

  return (
    <ThemeContext.Provider value={ctx}>
      <ConfigProvider
        theme={themeConfig}
        tag={tagConfig}
        locale={i18n.language.startsWith("zh") ? zhCN : enUS}
      >
        {children}
      </ConfigProvider>
    </ThemeContext.Provider>
  );
}
