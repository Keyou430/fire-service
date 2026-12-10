"""在扫描任务内使用同一 Sonar 服务，仅记录问题位置和重复块元数据。"""
import base64
import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def main():
    out = Path('.sonar-ci')
    key = json.loads((out / 'gate-result.json').read_text())['projectKey']
    auth = base64.b64encode((os.environ['SONAR_TOKEN'] + ':').encode()).decode()

    def fetch(endpoint, **query):
        url = os.environ['SONAR_HOST_URL'].rstrip('/') + '/api/' + endpoint
        request = Request(url + '?' + urlencode(query), headers={'Authorization': 'Basic ' + auth})
        with urlopen(request, timeout=30) as response:
            return json.load(response)

    def pages(endpoint, field, **query):
        page = 1
        while True:
            data = fetch(endpoint, p=page, ps=100, **query)
            yield from data[field]
            if page * 100 >= data['paging']['total']:
                break
            page += 1

    issues = [{k: item.get(k) for k in ('rule', 'component', 'line', 'message')}
              for item in pages('issues/search', 'issues', componentKeys=key, types='BUG', resolved='false')]
    duplicates = {}
    for file in pages('measures/component_tree', 'components', component=key,
                      metricKeys='duplicated_lines', qualifiers='FIL', strategy='leaves'):
        if any(float(m.get('value', 0)) > 0 for m in file.get('measures', [])):
            duplicates[file['path']] = fetch('duplications/show', key=file['key'])
    (out / 'locations.json').write_text(json.dumps({'issues': issues, 'duplicates': duplicates}), encoding='utf-8')


if __name__ == '__main__':
    main()
