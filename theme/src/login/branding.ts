import type { KcContext } from "./KcContext";

/** Realm attribute key (set in Keycloak Admin → Realm settings → Attributes). */
export const HOSPITAL_LOGO_ATTR = "loginLogoUrl";

type RealmWithAttrs = KcContext["realm"] & {
    attributes?: Record<string, string>;
};

/**
 * Hospital logo + always show XelerAIT.
 * Prefer realm attribute `loginLogoUrl` when exposed to kcContext;
 * else try theme resource `img/hospitals/{realm.name}.png`.
 */
export function getHospitalLogoUrl(kcContext: KcContext): string | undefined {
    const realm = kcContext.realm as RealmWithAttrs;
    const fromAttr = realm.attributes?.[HOSPITAL_LOGO_ATTR]?.trim();
    if (fromAttr) {
        return fromAttr;
    }

    const fromProperties = (kcContext.properties as { LOGIN_LOGO_URL?: string })?.LOGIN_LOGO_URL?.trim();
    if (fromProperties) {
        return fromProperties;
    }

    // Bundled / dropped file named after the realm (e.g. hospital-meridian.png)
    const resourcesPath = kcContext.url.resourcesPath?.replace(/\/$/, "");
    if (resourcesPath && realm.name) {
        return `${resourcesPath}/img/hospitals/${realm.name}.png`;
    }

    return undefined;
}
