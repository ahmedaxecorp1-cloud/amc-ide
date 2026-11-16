/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

const REDACTED = '[REDACTED]';

const SECRET_PATTERNS: readonly RegExp[] = [
	/sk-ant-[A-Za-z0-9_\-]{12,}/g,
	/sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{12,}/g,
	/AIza[0-9A-Za-z_\-]{16,}/g,
	/(Bearer\s+)[A-Za-z0-9._\-]{16,}/gi,
	/((?:x-api-key|x-goog-api-key|authorization)\s*[:=]\s*['"]?)([^\s'",;}]+)/gi,
	/([?&](?:api_)?key=)([^&\s'"]+)/gi
];

/**
 * Scrubs known API keys, session bearer tokens, auth headers, and query-string keys from text.
 */
export function redactNexusSecrets(input: string, extraSecrets: readonly string[] = []): string {
	if (!input) {
		return input;
	}

	let output = input;
	const sortedSecrets = [...extraSecrets]
		.map(s => s.trim())
		.filter(s => s.length >= 4)
		.sort((a, b) => b.length - a.length);

	for (const secret of sortedSecrets) {
		if (output.includes(secret)) {
			output = output.split(secret).join(REDACTED);
		}
	}

	output = output.replace(SECRET_PATTERNS[0], REDACTED);
	output = output.replace(SECRET_PATTERNS[1], REDACTED);
	output = output.replace(SECRET_PATTERNS[2], REDACTED);
	output = output.replace(SECRET_PATTERNS[3], `$1${REDACTED}`);
	output = output.replace(SECRET_PATTERNS[4], `$1${REDACTED}`);
	output = output.replace(SECRET_PATTERNS[5], `$1${REDACTED}`);
	return output;
}

/**
 * Returns a non-sensitive suffix hint without exposing meaningful secret characters.
 */
export function maskApiKeyHint(secret: string): string {
	const trimmed = secret.trim();
	if (trimmed.length < 8) {
		return '••••••••';
	}
	return `••••${trimmed.slice(-4)}`;
}
