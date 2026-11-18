import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { keycloakify } from "keycloakify/vite-plugin";

// https://vitejs.dev/config/
export default defineConfig({
    plugins: [
        react(),
        keycloakify({
            themeName: "xelerait",
            accountThemeImplementation: "none",
            environmentVariables: [
                {
                    name: "LOGIN_LOGO_URL",
                    default: ""
                }
            ],
            keycloakVersionTargets: {
                "22-to-25": false,
                "all-other-versions": "xelerait-keycloak-theme-26.jar"
            }
        })
    ]
});
