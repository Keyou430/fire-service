import json
import pytest
from app.yiyi_diagnostics import diagnostic, safe_message


@pytest.mark.parametrize("secret", ["private-token", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature", "不能显示的密码"])
def test_diagnostic_removes_known_secrets_credentials_and_signed_media(secret):
    text = '视频发送失败 token="' + secret + '" https://media.test/a?sign=SIGNATURE data:video/mp4;base64,AAAA 13812345678'
    result = diagnostic("yiyi_business_error", upstream_message=text, request_id=secret,
                        upstream_code=secret, secrets=(secret,))
    encoded = json.dumps(result,ensure_ascii=False)
    assert secret not in encoded
    assert "SIGNATURE" not in encoded and "AAAA" not in encoded and "13812345678" not in encoded
    assert "视频发送失败" in result["upstreamMessage"]
    assert result["upstreamCode"] is None and result["upstreamRequestId"] is None


def test_error_text_is_bounded_and_has_no_html_controls_or_opaque_english_payload():
    text = safe_message('<script>private_payload</script> 无效的wcid\r\n密码="不能显示的密码"')
    assert "<" not in text and "\n" not in text and "private_payload" not in text
    assert "不能显示的密码" not in text and "无效的wcid" in text
    assert len(safe_message("错误" * 10000)) <= 400


@pytest.mark.parametrize("value", [{}, [], 123, True])
def test_malformed_error_summary_is_not_mistaken_for_a_specific_cause(value):
    from app.yiyi_diagnostics import delivery_diagnostic
    result=delivery_diagnostic({"errorMsg":value},complete=True)
    assert result["code"]=="yiyi_delivery_failed_detail_missing"
    assert result["upstreamMessage"] is None


def test_numeric_zero_upstream_code_is_preserved_not_treated_as_missing():
    from app.yiyi_diagnostics import delivery_diagnostic
    result=delivery_diagnostic({"errorCode":0,"errorMsg":"没有消息回执"},complete=True)
    assert result["upstreamCode"]=="0" and result["code"]=="yiyi_delivery_failed"
