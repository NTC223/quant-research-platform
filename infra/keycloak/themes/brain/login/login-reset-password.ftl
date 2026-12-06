<#import "template.ftl" as layout>
<@layout.registrationLayout displayInfo=false displayMessage=!messagesPerField.existsError('username'); section>
    <#if section = "header">
        ${msg("emailForgotTitle")}
    <#elseif section = "form">
        <div class="forgot-password__container">
            <div class="forgot-password__content">
                <span class="forgot-password__info">${msg("emailInstruction")}</span>
                <form class="auth__content" id="kc-reset-password-form" action="${url.loginAction}" method="post">
                    <div class="field form__field">
                        <label for="username" class="form__label"><span>Email</span></label>
                        <div class="form__input">
                            <input type="text" id="username" name="username" autofocus value="${(auth.attemptedUsername!'')}"
                                   aria-invalid="<#if messagesPerField.existsError('username')>true</#if>"/>
                        </div>
                        <div class="input__error">
                            <#if messagesPerField.existsError('username')>
                                <span class="error" aria-live="polite">${kcSanitize(messagesPerField.get('username'))?no_esc}</span>
                            </#if>
                        </div>
                    </div>
                    <div class="field form__field">
                        <button class="button button--md" type="submit"><span>${msg("doSubmit")}</span></button>
                    </div>
                </form>
            </div>
        </div>
    </#if>
</@layout.registrationLayout>
