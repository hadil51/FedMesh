import json, re
s = open('../orchestrateur/fl_state_machine.asl.json', encoding='utf-8').read()
s = s.replace('-482915', '-tf-482915')
s = re.sub(r'(function:fedmesh-fl-\w+)"', r'\1-tf"', s)
d = json.loads(s)
jb = d['States']['EntrainerTrois']['ItemProcessor']['States']['JobSageMaker']
jb['Retry'] = [{
    "ErrorEquals": ["SageMaker.AmazonSageMakerException", "SageMaker.ThrottlingException", "SageMaker.ResourceLimitExceededException"],
    "IntervalSeconds": 10, "MaxAttempts": 5, "BackoffRate": 2
}]
json.dump(d, open('fl_state_machine_tf.asl.json', 'w', encoding='utf-8'), indent=2)
print("ok")