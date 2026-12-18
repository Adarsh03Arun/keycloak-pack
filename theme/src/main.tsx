import { createRoot } from "react-dom/client";
import { StrictMode } from "react";
import { KcPage } from "./kc.gen";
import { getKcContextMock } from "./login/KcPageStory";

// Local preview: `npm run dev` renders the XelerAIT login without a live Keycloak.
if (import.meta.env.DEV && !window.kcContext) {
    window.kcContext = getKcContextMock({
        pageId: "login.ftl",
        overrides: {
            realm: {
                displayName: "XelerAIT",
                displayNameHtml: "XelerAIT",
                name: "tch",
                registrationAllowed: false,
                resetPasswordAllowed: true,
                rememberMe: true,
                loginWithEmailAllowed: true,
                registrationEmailAsUsername: false,
                password: true
            },
            // Local preview only — real Keycloak fills this when IdP "google" is enabled.
            social: {
                displayInfo: true,
                providers: [
                    {
                        alias: "google",
                        providerId: "google",
                        displayName: "Google",
                        loginUrl: "#google-sign-in-preview",
                        iconClasses: "fa fa-google",
                        guiOrder: "1"
                    }
                ]
            }
        }
    });
}

createRoot(document.getElementById("root")!).render(
    <StrictMode>
        {!window.kcContext ? (
            <h1>No Keycloak Context</h1>
        ) : (
            <KcPage kcContext={window.kcContext} />
        )}
    </StrictMode>
);
